import { Link } from 'react-router-dom';
import type { DeskState } from '../../lib/types';
import { isRealPosture, postureContext } from '../../lib/desk';
import { Card, PostureChip } from '../console';

export function PostureCard({ state }: { state: DeskState }) {
  const { sensors } = state;
  const context = postureContext(state);
  return <Card className="grid content-start gap-3 p-5">
    <h2 className="text-base font-semibold">Posture</h2>
    <div><PostureChip label={sensors.posture} confidence={isRealPosture(sensors.posture) ? sensors.confidence : null} /></div>
    {context && <p className="m-0 text-sm leading-6 text-muted-strong">{context}</p>}
    <Link to="/calibrate" state={{ from: '/desk' }} className="w-fit text-sm font-semibold text-pine underline-offset-4 hover:underline">Recalibrate</Link>
  </Card>;
}
