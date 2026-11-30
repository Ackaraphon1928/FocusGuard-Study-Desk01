import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

export interface SeriesPoint {
  /** Stable key for the bucket (its start time). */
  key: string;
  /** Short tick label ("16:05", "Mon"). */
  label: string;
  /** Longer label for the tooltip and the text table ("Mon 1 Dec, 16:05"). */
  fullLabel: string;
  /** null means nothing was read in this bucket: a gap, never zero. */
  value: number | null;
}

interface Props {
  /** Names the chart for assistive tech; the visible title is the caller's heading. */
  title: string;
  points: SeriesPoint[];
  kind: 'bar' | 'line';
  /** Shown after values: "min", "%", "°C". */
  unit: string;
  digits?: number;
  /** Fixed value axis, e.g. [0, 100] for a percentage. Defaults to starting at 0 for bars and fitting the data for lines. */
  domain?: [number, number];
  /** Shown in place of the chart when no bucket has a value. */
  emptyText: string;
  height?: number;
}

const tick = { fontSize: 12, fill: 'var(--muted-strong)' };

function formatValue(value: number | null, unit: string, digits: number): string {
  return value == null ? 'No reading' : `${value.toLocaleString('en', { maximumFractionDigits: digits, minimumFractionDigits: digits })} ${unit}`;
}

/**
 * One series, one hue (pine), gaps where nothing was read. Colours are CSS variables, so the chart follows the theme.
 * A visually hidden table repeats the values for screen readers.
 */
export function SeriesChart({ title, points, kind, unit, digits = 0, domain, emptyText, height = 200 }: Props) {
  if (!points.some(point => point.value != null)) {
    return <p className="flex items-center justify-center px-4 text-center text-sm text-muted-strong" style={{ height }}>{emptyText}</p>;
  }
  const axis = <>
    <CartesianGrid stroke="var(--line)" vertical={false} />
    <XAxis dataKey="label" tick={tick} axisLine={{ stroke: 'var(--line)' }} tickLine={false} interval="preserveStartEnd" minTickGap={16} />
    <YAxis tick={tick} axisLine={false} tickLine={false} width={44} domain={domain ?? (kind === 'bar' ? [0, (dataMax: number) => Math.max(1, Math.ceil(dataMax))] : ['auto', 'auto'])} allowDecimals={false}
      tickFormatter={(value: number) => value.toLocaleString('en', { maximumFractionDigits: digits })} />
    <Tooltip cursor={{ stroke: 'var(--line)', fill: 'var(--sage-light)' }} content={({ active, payload }) => {
      const point = payload?.[0]?.payload as SeriesPoint | undefined;
      if (!active || !point) return null;
      return <div className="rounded-lg border border-line bg-surface px-3 py-2 text-ink shadow-dialog">
        <p className="text-xs text-muted-strong">{point.fullLabel}</p>
        <p className="mt-1 text-sm font-semibold tabular-nums">{formatValue(point.value, unit, digits)}</p>
      </div>;
    }} />
  </>;
  const margin = { top: 8, right: 8, bottom: 0, left: 0 };
  return <div>
    <div role="img" aria-label={`${title}. Buckets with no reading are left blank.`} style={{ height }}>
      <ResponsiveContainer width="100%" height="100%" minWidth={0}>
        {kind === 'bar'
          ? <BarChart data={points} margin={margin} accessibilityLayer={false}>{axis}<Bar dataKey="value" fill="var(--pine)" radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} /></BarChart>
          : <LineChart data={points} margin={margin} accessibilityLayer={false}>{axis}<Line type="linear" dataKey="value" stroke="var(--pine)" strokeWidth={2} connectNulls={false} dot={{ r: 2.5, fill: 'var(--pine)', stroke: 'var(--pine)' }} activeDot={{ r: 4, fill: 'var(--pine)', stroke: 'var(--surface)', strokeWidth: 2 }} isAnimationActive={false} /></LineChart>}
      </ResponsiveContainer>
    </div>
    <table className="sr-only">
      <caption>{title}</caption>
      <thead><tr><th scope="col">When</th><th scope="col">Value</th></tr></thead>
      <tbody>{points.map(point => <tr key={point.key}><th scope="row">{point.fullLabel}</th><td>{formatValue(point.value, unit, digits)}</td></tr>)}</tbody>
    </table>
  </div>;
}
