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
  const dynAccel = sensors.accel_dyn_g;
  const hasImu = rate != null || dynAccel != null;

  return <Card className="flex min-w-0 flex-col p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="flex items-center gap-2 text-sm font-semibold"><Move3d className="size-4 text-pine" aria-hidden="true" />Chair motion (IMU)</h3>
      <Badge tone="muted">{!hasImu ? 'Awaiting all axes' : state.mode === 'demo' ? 'Simulated' : 'Live reading'}</Badge>
    </div>
    <div className="mt-5 grid gap-5 sm:grid-cols-2">
      <div>
        <p className="text-xs text-muted">Gyroscope rotation rate</p>
        <p className="mt-1 text-3xl font-semibold tracking-tight tabular-nums">{formatNumber(rate, 1)} <span className="text-sm font-medium tracking-normal text-muted">°/s</span></p>
        <dl className="mt-3 grid grid-cols-3 gap-2">
          {axes.map((axis) => <div key={`gyro-${axis}`} className="rounded-lg bg-sage-light p-2.5">
            <dt className="text-[11px] font-medium text-pine">{axis.toUpperCase()} axis</dt>
            <dd className="mt-1 text-xs font-semibold tabular-nums">{formatNumber(sensors[`gyro_${axis}`], 1)}<span className="ml-1 text-[10px] font-normal text-muted">°/s</span></dd>
          </div>)}
        </dl>
      </div>
      <div>
        <p className="text-xs text-muted">Dynamic acceleration (gravity-mitigated)</p>
        <p className="mt-1 text-3xl font-semibold tracking-tight tabular-nums">{formatNumber(dynAccel, 3)} <span className="text-sm font-medium tracking-normal text-muted">g</span></p>
        <dl className="mt-3 grid grid-cols-3 gap-2">
          {axes.map((axis) => <div key={`accel-${axis}`} className="rounded-lg bg-sage-light p-2.5">
            <dt className="text-[11px] font-medium text-pine">{axis.toUpperCase()} axis</dt>
            <dd className="mt-1 text-xs font-semibold tabular-nums">{formatNumber(sensors[`accel_${axis}`], 3)}<span className="ml-1 text-[10px] font-normal text-muted">g</span></dd>
          </div>)}
        </dl>
      </div>
    </div>
    <div className="mt-auto pt-4 text-xs leading-5 text-muted">Rotation rate and gravity-mitigated acceleration from the chair IMU. <Link to="/analytics" className="font-semibold text-pine hover:underline">View motion history</Link></div>
  </Card>;
}

export const ChairMotionCard = GyroscopeCard;
