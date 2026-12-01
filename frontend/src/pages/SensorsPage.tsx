import { Link } from 'react-router-dom';
import { Camera, Crosshair } from 'lucide-react';
import { useDesk } from '../lib/queries';
import { calibrationOf, deviceRows, deviceSummary, useVisionStatus } from '../lib/desk';
import { buttonClasses, Card, DeviceRow, LoadingState } from '../components/console';

export function SensorsPage() {
  const desk = useDesk();
  const state = desk.data;
  const vision = useVisionStatus(state !== undefined && state.vision_source !== 'simulated');
  const rows = state ? deviceRows(state, calibrationOf(vision.data)) : [];
  return <div className="grid gap-6">
    <div className="grid gap-2">
      <h1 className="type-display-l">Desk &amp; sensors</h1>
      {state && <p className="m-0 text-sm text-muted-strong">{deviceSummary(rows)}</p>}
    </div>
    {!state ? <LoadingState variant="sensors" message="Waiting for your desk…" /> : <>
      <Card className="px-5"><ul aria-label="Parts of the desk" className="m-0 list-none p-0">
        {rows.map(({ id, ...row }) => <li key={id}><DeviceRow {...row} /></li>)}
      </ul></Card>
      <div className="flex flex-wrap gap-3">
        <Link to="/calibrate" state={{ from: '/sensors' }} className={buttonClasses({ variant: 'secondary' })}><Crosshair aria-hidden />Recalibrate posture</Link>
        <Link to="/settings/admin#camera" className={buttonClasses({ variant: 'secondary' })}><Camera aria-hidden />Camera setup</Link>
      </div>
    </>}
  </div>;
}
