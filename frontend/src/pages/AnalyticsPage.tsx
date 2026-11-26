import { useMemo, useState } from 'react';
import { Bell, Camera, Download, Leaf, UserRound } from 'lucide-react';
import type { HistoryPoint } from '../lib/types';
import { exportUrl } from '../lib/api';
import { useDesk, useEvents, useHistory, useMetrics } from '../lib/queries';
import { formatNumber } from '../lib/format';
import { historyMetrics, observationTimeline, recordedPosture, recordedScore } from '../lib/studyConditions';
import { Badge, Card, ErrorNotice, LoadingState, StatCard } from '../components/ui';
import { ObservationTimeline } from '../components/ObservationTimeline';
import { HistoryChart } from '../components/charts/HistoryChart';

const windows = [{ minutes: 15, label: '15 min' }, { minutes: 60, label: '1 hour' }, { minutes: 360, label: '6 hours' }, { minutes: 1440, label: '24 hours' }];

function percent(value: number, denominator: number) {
  return denominator ? `${formatNumber(value / denominator * 100)}%` : '—';
}

function summarize(points: HistoryPoint[], minimumConfidence: number) {
  let scores = 0;
  let scoreTotal = 0;
  let coverageTotal = 0;
  let coverageCount = 0;
  let occupancyReadings = 0;
  let occupied = 0;
  let classified = 0;
  let upright = 0;
  for (const point of points) {
    if (point.occupancy_input !== 0 && point.occupancy_input !== 1) continue;
    occupancyReadings++;
    if (point.occupancy_input === 0) continue;
    occupied++;
    const score = recordedScore(point);
    if (score != null) {
      scores++;
      scoreTotal += score;
      if (point.score_coverage_percent != null) {
        coverageTotal += point.score_coverage_percent;
        coverageCount++;
      }
    }
    const pose = recordedPosture(point, minimumConfidence);
    if (pose === 'UNKNOWN' || pose === 'NO_PERSON') continue;
    classified++;
    if (pose === 'GOOD') upright++;
  }
  return { scores, score: scores ? scoreTotal / scores : null, scoreCoverage: coverageCount ? coverageTotal / coverageCount : null, occupancyReadings, occupied, classified, upright };
}

export function AnalyticsPage() {
  const desk = useDesk();
  const mode = desk.data?.mode ?? 'demo';
  const pcCamera = mode === 'demo' && desk.data?.vision_source === 'pc_camera';
  const [minutes, setMinutes] = useState(60);
  const history = useHistory(mode, minutes);
  const events = useEvents(mode);
  const metrics = useMetrics();
  const minimumConfidence = desk.data?.settings.confidence_min ?? 0.6;
  const points = useMemo(() => (history.data ?? []).filter((point) => point.mode === mode), [history.data, mode]);
  const stats = useMemo(() => summarize(points, minimumConfidence), [points, minimumConfidence]);
  const timeline = useMemo(() => observationTimeline(points, minimumConfidence), [points, minimumConfidence]);
  const now = Date.parse(desk.data?.now ?? '');
  const start = now - minutes * 60_000;
  const warnings = (events.data ?? []).filter((event) => {
    const time = Date.parse(event.timestamp);
    return event.mode === mode && /WARNING|REMINDER/.test(event.event_type) && time >= start && time <= now;
  });
  const hourly = Array.from({ length: 24 }, (_, hour) => warnings.filter((event) => new Date(event.timestamp).getHours() === hour).length);
  const hourlyMax = Math.max(1, ...hourly);
  const observedMetrics = metrics.data?.mode === mode
    && (metrics.data.vision_source ? metrics.data.vision_source === desk.data?.vision_source : !pcCamera) ? metrics.data : undefined;
  const fps = desk.data?.sensors.vision_available ? observedMetrics?.observed_fps ?? desk.data.sensors.fps : null;
  const historySources = new Set(points.map((point) => point.vision_source ?? (point.mode === 'demo' ? 'simulated' : 'gateway')));
  const hasPcHistory = historySources.has('pc_camera');
  const mixedHistory = historySources.size > 1;

  if (!desk.data) return <><ErrorNotice error={desk.error} /><LoadingState /></>;

  return <div className="space-y-6">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><h2 className="text-lg font-semibold text-ink">Your environment over time</h2><p className="mt-1 text-sm text-muted">{points.length >= 10_000 ? 'Showing the latest 10,000 readings within this window.' : 'Review conditions, occupancy, and posture in the same window.'}</p></div>
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-xl bg-sage-light p-1" role="group" aria-label="History window">
          {windows.map((window) => <button type="button" key={window.minutes} aria-pressed={minutes === window.minutes} onClick={() => setMinutes(window.minutes)} className={`rounded-lg px-3 py-2 text-xs font-medium transition sm:text-sm ${minutes === window.minutes ? 'bg-white text-pine shadow-sm' : 'text-muted hover:text-ink'}`}>{window.label}</button>)}
        </div>
        <a href={exportUrl('history', mode, minutes)} download aria-label="Export selected history as CSV" className="rounded-xl border border-line bg-white p-2.5 text-muted transition hover:bg-sage-light"><Download className="size-4" /></a>
      </div>
    </div>
    {(history.error || events.error) && <ErrorNotice error={history.error || events.error} />}
    {history.isPending && <p role="status" className="text-sm text-muted">Loading history…</p>}
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard label="Average conditions" value={stats.score == null ? '—' : `${formatNumber(stats.score, 1)} / 100`} caption={`${stats.scores.toLocaleString()} scored reading${stats.scores === 1 ? '' : 's'}${stats.scoreCoverage == null ? '' : ` · ${formatNumber(stats.scoreCoverage)}% average coverage`}`} icon={Leaf} />
      <StatCard label="Occupied share" value={percent(stats.occupied, stats.occupancyReadings)} caption={`${stats.occupied.toLocaleString()} of ${stats.occupancyReadings.toLocaleString()} known occupancy readings`} icon={UserRound} />
      <StatCard label="Upright share" value={percent(stats.upright, stats.classified)} caption={`${stats.classified.toLocaleString()} classified of ${stats.occupied.toLocaleString()} occupied readings`} icon={Camera} />
      <StatCard label="Reminders & warnings" value={warnings.length.toLocaleString()} caption="Recorded in the selected window" icon={Bell} />
    </div>
    <Card className="min-w-0 p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h3 className="font-semibold text-ink">Score and desk activity</h3><p className="mt-1 text-xs leading-5 text-muted">The trend shows occupied readings scored with the current formula. Unscored readings appear as gaps.</p></div>
        {points.length > 0 && <Badge tone="muted">{mixedHistory ? 'Mixed vision sources' : hasPcHistory ? 'PC pose + simulated sensors' : mode === 'demo' ? 'Simulated' : 'Local telemetry'}</Badge>}
      </div>
      <div className="mt-3"><HistoryChart points={points} metric="score" height={220} /></div>
      <div className="mt-4 border-t border-line">
        <ObservationTimeline timeline={timeline} />
        {timeline.occupancy.length > 0 && <p className="mt-3 text-xs leading-5 text-muted">Use the two tracks to see whether the camera and binary occupancy agree. Hover over a segment to see its span and source.</p>}
      </div>
    </Card>
    <div className="grid gap-4 lg:grid-cols-2">
      {historyMetrics.filter(metric => metric.key !== 'score').map((metric) => <Card className="min-w-0 p-5 sm:p-6" key={metric.key}>
        <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
          <div><h3 className="font-semibold text-ink">{metric.label}</h3><p className="mt-1 text-xs leading-5 text-muted">{metric.key === 'rotation_rate' ? 'Combined angular rate from the X, Y and Z axes (°/s)' : `${metric.unit} · All observed readings`}</p></div>
          <Badge tone="muted">{mode === 'demo' ? 'Simulated' : 'Local telemetry'}</Badge>
        </div>
        <HistoryChart points={points} metric={metric.key} />
      </Card>)}
      <Card className="p-5 sm:p-6">
        <h3 className="font-semibold text-ink">Reminders by local hour</h3>
        <div className="mt-4 space-y-2" aria-label="Warning counts by local hour">
          {[0, 12].map(firstHour => <div key={firstHour}>
            <div className="grid grid-cols-12 gap-1.5">{hourly.slice(firstHour, firstHour + 12).map((count, index) => {
              const hour = firstHour + index;
              const label = `${String(hour).padStart(2, '0')}:00 · ${count} warning${count === 1 ? '' : 's'}`;
              return <div key={hour} className="flex aspect-square items-center justify-center rounded-md text-xs font-medium" style={{ backgroundColor: count === 0 ? '#f0f2ec' : `rgba(81, 124, 74, ${0.2 + count / hourlyMax * 0.8})`, color: count / hourlyMax > 0.65 ? '#fff' : '#485844' }} title={label} aria-label={label}>{count || '·'}</div>;
            })}</div>
            <div className="mt-1 flex justify-between text-xs text-muted"><span>{firstHour === 0 ? '00:00' : '12:00'}</span><span>{firstHour === 0 ? '11:00' : '23:00'}</span></div>
          </div>)}
        </div>
      </Card>
      <Card className="p-5 sm:p-6">
        <h3 className="font-semibold text-ink">Live diagnostics</h3>
        {metrics.error && <div className="mt-4"><ErrorNotice error={metrics.error} /></div>}
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <Diagnostic label="Vision throughput" value={fps == null ? 'Unavailable' : `${formatNumber(fps, 1)} FPS`} description={pcCamera ? 'Measured camera processing rate on the Python backend machine.' : mode === 'demo' ? 'Simulated value; run PC camera or Pi vision to measure throughput.' : 'Reported by your local vision gateway.'} />
          <Diagnostic label="Publisher to gateway latency" value={mode === 'demo' || observedMetrics?.ingestion_latency_ms.mean == null ? 'Awaiting samples' : `${formatNumber(observedMetrics.ingestion_latency_ms.mean, 1)} ms`} description={mode === 'demo' ? 'Physical latency requires hardware observations.' : `p95 ${formatNumber(observedMetrics?.ingestion_latency_ms.p95, 1)} ms · ${observedMetrics?.ingestion_latency_ms.samples ?? 0} samples. Synchronized clocks required.`} />
          <Diagnostic label="Posture accuracy / F1" value="Awaiting trials" description="Compare predictions against labeled camera samples." />
          <Diagnostic label="Distance MAE / actuator latency" value="Awaiting trials" description="Compare reference distances and physical actuator timestamps." />
        </div>
        <div className="mt-5 flex flex-wrap gap-x-4 gap-y-2 border-t border-line pt-4 text-xs text-muted"><span>Accepted telemetry <strong>{formatNumber(observedMetrics?.telemetry_messages)}</strong></span><span>Rejected messages <strong>{formatNumber(observedMetrics?.invalid_messages)}</strong></span></div>
      </Card>
    </div>
  </div>;
}

function Diagnostic({ label, value, description }: { label: string; value: string; description: string }) {
  return <div><p className="text-xs text-muted">{label}</p><p className="mt-1.5 text-lg font-semibold tracking-tight text-ink">{value}</p><p className="mt-1.5 text-xs leading-relaxed text-muted">{description}</p></div>;
}
