import { ChevronDown, Droplets, PersonStanding, Thermometer, Volume2 } from 'lucide-react';
import { clamp, formatNumber } from '../lib/format';
import { occupancyLabel, postureNames, scoreFactors } from '../lib/studyConditions';
import type { DeskState } from '../lib/types';
import { Card } from './ui';

const factorIcons = { noise: Volume2, temperature: Thermometer, humidity: Droplets, posture: PersonStanding };
const scoreArc = 'M 30 141 A 84 84 0 1 1 170 141';
const scoreStatuses = { EMPTY: 'Score paused', UNAVAILABLE: 'Not enough data', GOOD: 'Good conditions', FAIR: 'Fair conditions', 'NEEDS ATTENTION': 'Needs attention' };

function measurement(value: number | null, unit: string) {
  return value == null ? 'Awaiting reading' : `${formatNumber(value, 1)} ${unit}`;
}

export function ConditionScore({ state }: { state: DeskState }) {
  const { score, sensors } = state;
  const occupied = sensors.occupied;
  const cameraFallback = occupied == null && state.occupancy === 'USER_PRESENT';
  const present = occupied === 1 || cameraFallback;
  const total = score.total;
  const partial = total != null && score.coverage_percent < 100;
  const readings = {
    noise: measurement(sensors.noise_dbfs, 'dBFS'),
    temperature: measurement(sensors.temperature_c, '°C'),
    humidity: measurement(sensors.humidity_percent, '% RH'),
    posture: postureNames[sensors.posture],
  };
  const priority = scoreFactors.reduce<(typeof scoreFactors)[number] | null>((largest, factor) => {
    const value = score.components[factor.key];
    if (value == null || value >= 100 || score.weights[factor.key] <= 0) return largest;
    const loss = (100 - value) * score.weights[factor.key];
    const largestLoss = largest ? (100 - (score.components[largest.key] ?? 100)) * score.weights[largest.key] : 0;
    return loss > largestLoss ? factor : largest;
  }, null);

  return <Card className="min-w-0 border-pine-dark bg-pine-dark! p-5 text-white sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <h3 className="text-sm font-semibold sm:text-base">Study Condition Score</h3>
      <span className="inline-flex items-center gap-2 rounded-full bg-white/10 px-2.5 py-1.5 text-xs text-white/90">
        <span aria-hidden="true" className={`size-1.5 rounded-full ${present ? 'bg-lime' : 'bg-white/55'}`} />
        {cameraFallback ? 'Camera fallback' : occupancyLabel(occupied)}
        {occupied != null && <span className="text-white/65">{occupied}</span>}
      </span>
    </div>
    <div className="mt-4 grid items-center gap-x-7 gap-y-5 sm:grid-cols-[minmax(10rem,0.85fr)_minmax(13rem,1.15fr)]">
      <div className="text-center">
        <div className="relative mx-auto grid h-40 w-44 place-items-center sm:h-43 sm:w-48">
          <svg viewBox="0 0 200 165" className="absolute inset-0 h-full w-full" aria-hidden="true">
            <path d={scoreArc} fill="none" stroke="white" strokeOpacity="0.18" strokeWidth="9" strokeLinecap="round" />
            {total != null && total > 0 && <path d={scoreArc} pathLength="100" strokeDasharray={`${clamp(total)} 100`} fill="none" stroke="var(--color-lime)" strokeWidth="9" strokeLinecap="round" />}
          </svg>
          <div className="pt-2"><p className="text-5xl font-semibold tracking-tighter tabular-nums sm:text-6xl" aria-label={total == null ? 'Score unavailable' : `${formatNumber(total, 1)} out of 100`}>{formatNumber(total, 1)}</p><p className="mt-1.5 text-[11px] text-white/65">out of 100</p></div>
        </div>
        <p className="-mt-2 text-sm font-medium text-lime">{scoreStatuses[score.status]}</p>
        <p className="mt-1.5 text-xs text-white/70">{formatNumber(score.coverage_percent)}% coverage{partial ? ' · Partial score' : ''}</p>
      </div>
      <dl className="space-y-3">
        {scoreFactors.map(({ key, label }) => {
          const Icon = factorIcons[key];
          const value = score.components[key];
          const weight = score.weights[key];
          const points = score.contributions[key];
          return <div key={key}>
            <div className="flex items-center justify-between gap-2 text-xs">
              <dt className="flex items-center gap-2"><Icon aria-hidden="true" className="size-3.5 shrink-0 text-lime" />{label}</dt>
              <dd className="shrink-0 text-right text-white/75 tabular-nums">{readings[key]}</dd>
            </div>
            <div className="mt-1.5 flex items-center gap-2">
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/15" role={value == null ? undefined : 'meter'} aria-hidden={value == null || undefined} aria-label={`${label} suitability`} aria-valuemin={value == null ? undefined : 0} aria-valuemax={value == null ? undefined : 100} aria-valuenow={value ?? undefined}>
                {value != null && <div className="h-full rounded-full bg-lime motion-safe:transition-[width]" style={{ width: `${clamp(value)}%` }} />}
              </div>
              <div className="w-[5.75rem] shrink-0 text-right text-[11px] text-white/65 tabular-nums">{points == null ? `${formatNumber(weight * 100)}% weight` : `${formatNumber(points, 1)} pts`}</div>
            </div>
          </div>;
        })}
      </dl>
    </div>
    <div className="mt-5 border-t border-white/15 pt-3 text-xs leading-5 text-white/75">
      {total != null && priority && <p>Largest score opportunity is <strong className="font-medium text-white">{priority.label.toLowerCase()}</strong> · Target {priority.target}</p>}
      {total == null && <p>{occupied === 0 ? 'Scoring resumes when the desk is occupied.' : !present ? 'Waiting for the binary occupancy reading.' : `Scoring requires at least ${score.minimum_coverage_percent}% of the configured weight to be observable.`}</p>}
      <details className={`${total == null || priority ? 'mt-2 ' : ''}group`}>
        <summary className="flex cursor-pointer list-none items-center gap-2 font-medium text-lime">How the score works <ChevronDown className="size-3.5 transition-transform group-open:rotate-180" aria-hidden="true" /></summary>
        <p className="mt-2">Each bar shows suitability out of 100. Points use the weights of available inputs and add up to the score, with rounding. Missing inputs reduce coverage.</p>
        <ul className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1">{scoreFactors.map(({ key, label, target }) => <li key={key}>{label} · {formatNumber(score.weights[key] * 100)}% weight · {target}</li>)}</ul>
        <p className="mt-2">This project score summarizes desk conditions during occupancy.</p>
      </details>
    </div>
  </Card>;
}
