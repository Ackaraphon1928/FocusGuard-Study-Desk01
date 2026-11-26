import { useId, useMemo } from 'react';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { HistoryPoint } from '../../lib/types';
import { formatNumber, formatTime } from '../../lib/format';
import { historyMetrics, recordedScore, rotationRate, type HistoryMetric } from '../../lib/studyConditions';

export function HistoryChart({ points, metric, height = 210 }: { points: HistoryPoint[]; metric: HistoryMetric; height?: number }) {
  const gradientId = useId().replace(/:/g, '');
  const definition = historyMetrics.find((item) => item.key === metric) ?? historyMetrics[0]!;
  const data = useMemo(() => {
    const sorted = [...points].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
    const result: { timestamp: number; value: number | null; coverage?: number }[] = [];
    for (let index = 0; index < sorted.length; index += 1) {
      const point = sorted[index]!;
      const timestamp = Date.parse(point.timestamp);
      if (!Number.isFinite(timestamp)) continue;
      const previous = sorted[index - 1];
      if (previous && timestamp - Date.parse(previous.timestamp) > 5_000) {
        result.push({ timestamp: Date.parse(previous.timestamp) + 1, value: null });
      }
      const value = metric === 'score' ? recordedScore(point) : metric === 'rotation_rate' ? rotationRate(point) : point[metric];
      result.push({
        timestamp,
        value: typeof value === 'number' && Number.isFinite(value) ? value : null,
        coverage: metric === 'score' && value != null ? point.score_coverage_percent : undefined,
      });
    }
    return result;
  }, [points, metric]);

  if (!data.some((point) => point.value !== null)) {
    return <div className="flex items-center justify-center px-5 text-center text-sm text-stone-500" style={{ height }}>{metric === 'score' ? 'No scored occupied readings in this window.' : metric === 'noise_db' ? 'No calibrated sound-level readings in this window.' : 'No observed values in this window.'}</div>;
  }

  return <div role="img" aria-label={`${definition.label} history in ${definition.unit}. Missing readings and interrupted telemetry appear as gaps.`} style={{ height }}>
    <ResponsiveContainer width="100%" height="100%" minWidth={0}>
      <AreaChart data={data} margin={{ top: 12, right: 8, bottom: 0, left: -18 }} accessibilityLayer>
        <defs><linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={definition.color} stopOpacity={0.22} /><stop offset="100%" stopColor={definition.color} stopOpacity={0.01} /></linearGradient></defs>
        <CartesianGrid stroke="#e8e9e2" strokeDasharray="3 5" vertical={false} />
        <XAxis dataKey="timestamp" type="number" domain={['dataMin', 'dataMax']} tickFormatter={(value: number) => formatTime(new Date(value).toISOString())} tick={{ fontSize: 12, fill: '#85877c' }} axisLine={false} tickLine={false} minTickGap={55} />
        <YAxis domain={metric === 'score' || metric === 'humidity_percent' ? [0, 100] : ['auto', 'auto']} tick={{ fontSize: 12, fill: '#666f65' }} axisLine={false} tickLine={false} width={58} tickFormatter={(value: number) => value.toLocaleString('en', { maximumFractionDigits: definition.digits })} />
        <Tooltip content={({ active, payload, label }) => {
          const sample = payload?.[0]?.payload as (typeof data)[number] | undefined;
          if (!active || !sample) return null;
          return <div className="rounded-xl border border-line bg-white px-4 py-3 shadow-lg">
            <p className="mb-1 text-xs text-stone-600">{formatTime(Number(label))}</p>
            <p className="text-sm font-semibold text-ink">{formatNumber(sample.value, definition.digits)} {definition.unit}</p>
            {sample.coverage != null && <p className="mt-1 text-xs text-stone-600">{formatNumber(sample.coverage)}% coverage{sample.coverage < 100 ? ' · Partial score' : ''}</p>}
          </div>;
        }} />
        <Area type="linear" dataKey="value" stroke={definition.color} strokeWidth={2.25} fill={`url(#${gradientId})`} connectNulls={false}
          dot={({ cx, cy, index }) => data[index]?.value != null && data[index - 1]?.value == null && data[index + 1]?.value == null
            ? <circle key={index} cx={cx} cy={cy} r={3} fill={definition.color} /> : null}
          activeDot={{ r: 4, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </div>;
}
