import { useEffect, useRef, useState } from 'react';
import { Camera, CameraOff, Info, ScanLine } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { Badge, Button, ErrorNotice, type BadgeTone } from '../console';
import { api, ApiError } from '../../lib/api';
import { errorMessage, formatNumber } from '../../lib/format';
import { deskKeys, useVisionStatus, visionStatusKey } from '../../lib/queries';
import { notifyError } from '../../lib/toast';
import type { VisionSnapshot } from '../../lib/vision/protocol';
import { FormSection, ToggleRow } from './fields';
import { SegmentedControl } from './SegmentedControl';

type View = VisionSnapshot['view'];

const viewOptions: ReadonlyArray<{ value: View; label: string }> = [
  { value: 'front', label: 'Front' },
  { value: 'side', label: 'Side' },
];

function statusWords(snapshot: VisionSnapshot): { tone: BadgeTone; label: string } {
  switch (snapshot.status) {
    case 'running': return { tone: 'good', label: 'Camera on' };
    case 'loading': return { tone: 'info', label: 'Starting' };
    case 'error': return { tone: 'danger', label: 'Camera problem' };
    default: return { tone: 'muted', label: 'Camera off' };
  }
}

function calibrationWords(snapshot: VisionSnapshot): string {
  const calibration = snapshot.observation?.result.calibration;
  if (snapshot.status !== 'running') return 'Posture is calibrated while the camera is on.';
  if (calibration?.status === 'ready') return 'Calibrated. Recalibrate after you move the camera or change your seat.';
  if (calibration?.status === 'collecting') return `Collecting: ${calibration.frames} of ${calibration.required} good frames.`;
  return 'Not calibrated yet.';
}

/** Camera setup (C-18): start and stop, front or side view, calibrate posture, optional local preview. Errors are toasts. */
export function CameraSetup() {
  const queryClient = useQueryClient();
  const status = useVisionStatus();
  const [busy, setBusy] = useState<string | null>(null);
  const previewOwned = useRef(false);

  // The preview turns off when you leave this screen, if this screen turned it on.
  useEffect(() => () => {
    if (previewOwned.current) void api('/vision/preview', { method: 'POST', body: JSON.stringify({ enabled: false }), keepalive: true }).catch(() => {});
  }, []);

  const snapshot = status.data;

  async function run(name: string, request: () => Promise<VisionSnapshot>, describe: (error: unknown) => string = errorMessage) {
    setBusy(name);
    try {
      queryClient.setQueryData(visionStatusKey, await request());
      void queryClient.invalidateQueries({ queryKey: deskKeys.state });
    } catch (error) {
      // A 409 means the camera is in the wrong state; trying the same request again can't help.
      const stuck = error instanceof ApiError && error.status === 409;
      notifyError(describe(error), stuck ? undefined : { label: 'Try again', onAction: () => { void run(name, request, describe); } });
    } finally { setBusy(null); }
  }

  const post = (path: string, body: unknown) => () => api<VisionSnapshot>(path, { method: 'POST', body: JSON.stringify(body) });
  const running = snapshot?.status === 'running' || snapshot?.status === 'loading';
  const words = snapshot ? statusWords(snapshot) : null;
  const preview = Boolean(snapshot?.previewEnabled);

  return <FormSection id="camera" title="Camera" description="The camera reads your posture on this desk. Pictures are never saved or sent anywhere.">
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        {words ? <Badge tone={words.tone}>{words.label}</Badge> : <Badge tone="muted">{status.isError ? 'Status unavailable' : 'Checking…'}</Badge>}
        {snapshot?.status === 'running' && <span className="text-sm tabular-nums text-muted-strong">{formatNumber(snapshot.fps, 1)} frames per second{snapshot.delegate ? ` · ${snapshot.delegate}` : ''}</span>}
      </div>
      {snapshot?.error && <ErrorNotice tone="danger">{snapshot.error}</ErrorNotice>}

      <div className="flex flex-wrap gap-3">
        {running
          ? <Button variant="secondary" touch disabled={busy !== null} onClick={() => void run('stop', post('/vision/stop', {}))}><CameraOff aria-hidden />Stop camera</Button>
          : <Button touch disabled={busy !== null} onClick={() => void run('start', post('/vision/start', { camera_index: snapshot?.cameraIndex ?? 0, view: snapshot?.view ?? 'front' }))}><Camera aria-hidden />Start camera</Button>}
      </div>

      <div>
        <p className="text-sm font-medium">View</p>
        <SegmentedControl className="mt-2" label="Camera view" value={snapshot?.view ?? 'front'} options={viewOptions} disabled={busy !== null || !snapshot}
          onChange={view => void run('view', post('/vision/view', { view }))} />
        <p className="mt-2 max-w-prose text-xs leading-5 text-muted-strong">Front: the camera faces you, with your head and shoulders in view. Side: the camera sees you from the side. Changing the view clears your calibration.</p>
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">Calibrate posture</h3>
        <p className="mt-2 max-w-prose text-sm leading-6 text-muted-strong">Sit upright, look at your work, hold still for a few seconds.</p>
        <p className="mt-2 text-sm tabular-nums" role="status">{snapshot ? calibrationWords(snapshot) : ''}</p>
        <Button className="mt-4" variant="secondary" touch disabled={busy !== null}
          onClick={() => void run('calibrate', post('/vision/calibrate', {}), error => error instanceof ApiError && error.status === 409 ? 'Start the camera first.' : errorMessage(error))}>
          <ScanLine aria-hidden />Calibrate posture
        </Button>
      </div>

      <div className="border-t border-line pt-6">
        <ToggleRow id="camera-preview" title="Show a local preview" description="Shows the camera with your posture outline on this screen only. It is never saved or sent, and it turns off when you leave."
          checked={preview} disabled={busy !== null || !snapshot}
          onChange={enabled => { previewOwned.current = enabled; void run('preview', post('/vision/preview', { enabled })); }} />
        {preview && snapshot?.status === 'running' && <div className="mt-3 overflow-hidden rounded-xl border border-line bg-canvas" style={{ aspectRatio: '4 / 3' }}>
          <img src="/api/vision/preview.mjpeg" alt="Local camera preview with posture outline" className="size-full object-contain" />
        </div>}
        {preview && snapshot?.status !== 'running' && <p className="mt-3 flex items-center gap-2 text-sm text-muted-strong"><Info aria-hidden className="size-4" />The preview appears once the camera is on.</p>}
      </div>
    </div>
  </FormSection>;
}
