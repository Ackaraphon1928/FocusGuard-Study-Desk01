import { formatTime } from '../lib/format';
import { postureNames, visionSourceNames } from '../lib/studyConditions';
import type { ObservationSegment, OccupancyTrack, PostureTrack, observationTimeline } from '../lib/studyConditions';

const occupancyLabels: Record<OccupancyTrack, string> = { occupied: 'Occupied (1)', empty: 'Empty (0)', unknown: 'Occupancy unknown', gap: 'No telemetry' };
const cameraLabels: Record<PostureTrack, string> = { ...postureNames, gap: 'No telemetry' };
const gapPattern = 'repeating-linear-gradient(135deg, #f3f4ef 0, #f3f4ef 4px, #e6e9df 4px, #e6e9df 7px)';
const occupancyColors: Record<OccupancyTrack, string> = { occupied: '#527852', empty: '#b9c7ab', unknown: '#dcd8cf', gap: gapPattern };
const cameraColors: Record<PostureTrack, string> = { GOOD: '#527852', SLOUCH: '#ce9f56', LEAN_FORWARD: '#bd795f', LEAN_LEFT_RIGHT: '#9484a4', PHONE: '#577b94', NO_PERSON: '#b9c7ab', UNKNOWN: '#dcd8cf', gap: gapPattern };

function Track<T extends string>({ heading, label, series, colors, labels }: {
  heading: string;
  label: string;
  series: ObservationSegment<T>[];
  colors: Record<T, string>;
  labels: Record<T, string>;
}) {
  return <div>
    <h4 className="text-xs font-semibold">{heading}</h4>
    <div className="mt-2 flex h-7 overflow-hidden rounded-md" role="img" aria-label={label}>
      {series.map(({ start, end, value, source }) => <span key={start} style={{ flex: `${end - start} 1 0%`, background: colors[value] }}
        title={`${formatTime(start)}–${formatTime(end)} · ${labels[value]}${source ? ` · ${visionSourceNames[source]}` : ''}`} />)}
    </div>
    <ul className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1.5" aria-label={`${heading} legend`}>
      {(Object.entries(labels) as [T, string][]).map(([key, name]) => <li key={key} title={key} className="inline-flex items-center gap-1.5 text-xs text-muted">
        <span className="size-2.5 rounded-sm" style={{ background: colors[key] }} aria-hidden="true" />{name}
      </li>)}
    </ul>
  </div>;
}

export function ObservationTimeline({ timeline }: { timeline: ReturnType<typeof observationTimeline> }) {
  if (!timeline.occupancy.length) return <p className="py-5 text-sm text-muted">Occupancy and posture readings will appear here.</p>;

  return <div className="mt-5 space-y-4">
    <Track heading="Desk occupancy" label="Binary occupancy timeline from stored sensor observations" series={timeline.occupancy} colors={occupancyColors} labels={occupancyLabels} />
    <Track heading="Camera posture" label="Posture timeline from stored sensor observations" series={timeline.camera} colors={cameraColors} labels={cameraLabels} />
    <div className="flex justify-between text-xs text-muted"><span>{formatTime(timeline.start)}</span><span>{formatTime(timeline.end)}</span></div>
  </div>;
}
