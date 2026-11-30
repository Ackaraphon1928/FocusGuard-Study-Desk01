import { useEffect, useRef, useState } from 'react';
import { Camera, CameraOff, Eye, EyeOff, ScanLine } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { Badge, Button, ErrorNotice, type BadgeTone } from '../console';
import { ApiError } from '../../lib/api';
import { calibrateVision, setVisionPreview, setVisionView, startVision, stopVision } from '../../lib/vision-api';
import { errorMessage, formatNumber } from '../../lib/format';
import { deskKeys, useAssignments, useVisionStatus, visionStatusKey } from '../../lib/queries';
import { notifyError } from '../../lib/toast';
import type { VisionSnapshot } from '../../lib/vision/protocol';
import { FormSection } from './fields';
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

/**
 * Camera setup (C-18): start and stop, front or side view, calibrate posture. While this screen is open and the camera runs,
 * the local preview is on by itself (you need it to aim and calibrate); it turns off when you leave. Errors are toasts.
 */
export function CameraSetup() {
  const queryClient = useQueryClient();
  const status = useVisionStatus();
  const assignments = useAssignments();
  const assignmentLocked = assignments.locked;
  const assignmentLockedRef = useRef(assignmentLocked);
  const [busy, setBusy] = useState<string | null>(null);
  const previewOwned = useRef(false);
  const previewAsked = useRef(false);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    assignmentLockedRef.current = assignmentLocked;
  }, [assignmentLocked]);

  // The preview turns off when you leave this screen or close the tab, if this screen turned it on.
  useEffect(() => {
    const off = () => {
      if (!previewOwned.current || assignmentLockedRef.current) return;
      previewOwned.current = false;
      previewAsked.current = false;
      void setVisionPreview(false, true).catch(() => {});
    };
    window.addEventListener('pagehide', off);
    return () => { window.removeEventListener('pagehide', off); off(); };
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

  const running = snapshot?.status === 'running' || snapshot?.status === 'loading';
  const words = snapshot ? statusWords(snapshot) : null;
  const preview = Boolean(snapshot?.previewEnabled);
  const cameraOn = snapshot?.status === 'running';

  // Turn the preview on once the camera is running, unless you hid it on this visit or an assignment is locking.
  useEffect(() => {
    if (!cameraOn || preview || hidden || previewAsked.current || assignments.isLoading || assignmentLocked) return;
    previewAsked.current = true;
    previewOwned.current = true;
    void setVisionPreview(true)
      .then(next => queryClient.setQueryData(visionStatusKey, next))
      .catch(() => { previewAsked.current = false; });
  }, [cameraOn, preview, hidden, assignments.isLoading, assignmentLocked, queryClient]);

  function setPreview(enabled: boolean) {
    setHidden(!enabled);
    previewOwned.current = enabled;
    previewAsked.current = enabled;
    void run('preview', () => setVisionPreview(enabled));
  }

  return <FormSection id="camera" title="Camera" description="The camera reads your posture on this desk. Pictures are never saved or sent anywhere.">
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        {words ? <Badge tone={words.tone}>{words.label}</Badge> : <Badge tone="muted">{status.isError ? 'Status unavailable' : 'Checking…'}</Badge>}
        {snapshot?.status === 'running' && <span className="text-sm tabular-nums text-muted-strong">{formatNumber(snapshot.fps, 1)} frames per second{snapshot.delegate ? ` · ${snapshot.delegate}` : ''}</span>}
      </div>
      {snapshot?.error && <ErrorNotice tone="danger">{snapshot.error}</ErrorNotice>}

      <div className="flex flex-wrap gap-3">
        {running
          ? <Button variant="secondary" touch disabled={busy !== null} onClick={() => void run('stop', () => stopVision())}><CameraOff aria-hidden />Stop camera</Button>
          : <Button touch disabled={busy !== null} onClick={() => void run('start', () => startVision({ camera_index: snapshot?.cameraIndex ?? 0, view: snapshot?.view ?? 'front' }))}><Camera aria-hidden />Start camera</Button>}
      </div>

      <div>
        <p className="text-sm font-medium">View</p>
        <SegmentedControl className="mt-2" label="Camera view" value={snapshot?.view ?? 'front'} options={viewOptions} disabled={busy !== null || !snapshot}
          onChange={view => void run('view', () => setVisionView(view))} />
        <p className="mt-2 max-w-prose text-xs leading-5 text-muted-strong">Front: the camera faces you, with your head and shoulders in view. Side: the camera sees you from the side. Changing the view clears your calibration.</p>
      </div>

      <div className="border-t border-line pt-6">
        <h3 className="text-base font-semibold">Calibrate posture</h3>
        <p className="mt-2 max-w-prose text-sm leading-6 text-muted-strong">Sit upright, look at your work, hold still for a few seconds.</p>
        <p className="mt-2 text-sm tabular-nums" role="status">{snapshot ? calibrationWords(snapshot) : ''}</p>
        <Button className="mt-4" variant="secondary" touch disabled={busy !== null}
          onClick={() => void run('calibrate', calibrateVision, error => error instanceof ApiError && error.status === 409 ? 'Start the camera first.' : errorMessage(error))}>
          <ScanLine aria-hidden />Calibrate posture
        </Button>
      </div>

      <div className="border-t border-line pt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-base font-semibold">Preview</h3>
          {cameraOn && (preview
            ? <Button variant="ghost" disabled={busy !== null} onClick={() => setPreview(false)}><EyeOff aria-hidden />Hide preview</Button>
            : <Button variant="ghost" disabled={busy !== null} onClick={() => setPreview(true)}><Eye aria-hidden />Show preview</Button>)}
        </div>
        <p className="mt-2 max-w-prose text-sm leading-6 text-muted-strong">Shown on this screen while you set up, with your posture outline. It’s never saved or sent, and it turns off when you leave this page.</p>
        {preview && cameraOn && <div className="mt-3 overflow-hidden rounded-xl border border-line bg-canvas">
          <img src="/api/vision/preview.mjpeg" alt="Local camera preview with posture outline" className="block h-auto w-full" />
        </div>}
        {!cameraOn && <p className="mt-3 text-sm text-muted-strong">The preview appears once the camera is on.</p>}
      </div>
    </div>
  </FormSection>;
}
