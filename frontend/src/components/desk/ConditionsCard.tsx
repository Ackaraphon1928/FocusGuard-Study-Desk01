import type { DeskState } from '../../lib/types';
import { readingText } from '../../lib/desk';
import { scoreFactors } from '../../lib/studyConditions';
import { Card } from '../console';

const statusWords: Record<DeskState['score']['status'], string> = { GOOD: 'Good', FAIR: 'Fair', 'NEEDS ATTENTION': 'Needs attention', EMPTY: '', UNAVAILABLE: '' };

/** The Study Conditions score and its four parts, as plain numbers. No rings, no sparklines. */
export function ConditionsCard({ state }: { state: DeskState }) {
  const { score } = state;
  const usable = score.total !== null && score.status !== 'EMPTY' && score.status !== 'UNAVAILABLE';
  return <Card className="grid content-start gap-3 p-5">
    <h2 className="text-base font-semibold">Study conditions</h2>
    {usable
      ? <p className="m-0 flex flex-wrap items-baseline gap-x-2"><span className="type-stat">{Math.round(score.total ?? 0)}</span><span className="text-sm text-muted-strong">out of 100 · {statusWords[score.status]}</span></p>
      : <div className="grid gap-1"><p className="m-0 text-base font-semibold">Not enough readings yet</p><p className="m-0 text-sm text-muted-strong tabular-nums">The score uses {Math.round(score.coverage_percent)}% of its readings so far and needs {Math.round(score.minimum_coverage_percent)}%.</p></div>}
    <dl className="m-0">
      {scoreFactors.map(({ key, label }) => {
        const value = readingText(score.components[key]);
        return <div key={key} className="flex items-baseline justify-between gap-4 border-t border-line py-2.5 first:border-t-0">
          <dt className="text-sm text-muted-strong">{label}</dt>
          <dd className={value === null ? 'm-0 text-sm text-muted-strong' : 'm-0 text-sm font-semibold tabular-nums'}>{value ?? 'No reading'}</dd>
        </div>;
      })}
    </dl>
    <p className="m-0 text-xs leading-5 text-muted-strong">Describes your desk conditions, not how focused you are.</p>
  </Card>;
}
