import { Move3d } from 'lucide-react';
import { Link } from 'react-router-dom';
import { formatNumber } from '../lib/format';
import { rotationRate } from '../lib/studyConditions';
import type { DeskState } from '../lib/types';
import { Badge, Card } from './ui';

const axes = ['x', 'y', 'z'] as const;

export function GyroscopeCard({ state }: { state: DeskState }) {
  const { sensors } = state;
  const rate = rotationRate(sensors);
  return <Card className="flex min-w-0 flex-col p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="flex items-center gap-2 text-sm font-semibold"><Move3d className="size-4 text-pine" aria-hidden="true" />Gyroscope</h3>
      <Badge tone="muted">{rate == null ? 'Awaiting all axes' : state.mode === 'demo' ? 'Simulated' : 'Live reading'}</Badge>
    </div>
    <p className="mt-5 text-xs text-muted">Combined rotation rate</p>
    <p className="mt-1 text-4xl font-semibold tracking-tight tabular-nums">{formatNumber(rate, 1)} <span className="text-sm font-medium tracking-normal text-muted">°/s</span></p>
    <dl className="mt-4 grid grid-cols-3 gap-2.5">
      {axes.map((axis) => <div key={axis} className="rounded-lg bg-sage-light p-3">
        <dt className="text-xs font-medium text-pine">{axis.toUpperCase()} axis</dt>
        <dd className="mt-1.5 text-sm font-semibold tabular-nums">{formatNumber(sensors[`gyro_${axis}`], 1)}<span className="ml-1 text-[10px] font-normal text-muted">°/s</span></dd>
      </div>)}
    </dl>
    <div className="mt-auto pt-4 text-xs leading-5 text-muted">This measures rotation of the object holding the sensor. <Link to="/analytics" className="font-semibold text-pine hover:underline">View rotation history</Link></div>
  </Card>;
}
