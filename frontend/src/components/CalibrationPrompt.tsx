import { useState } from 'react';
import { ScanLine } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../lib/api';
import { errorMessage } from '../lib/format';
import { deskKeys, useVisionStatus, visionStatusKey } from '../lib/queries';
import { notifyError } from '../lib/toast';
import { calibrateVision } from '../lib/vision-api';
import { Button, Modal } from './console';

/**
 * A pop-up that recommends calibrating posture while the camera runs and no calibration exists.
 * Posture works without it, so "Later" hides it until the camera is stopped and started again or the view changes.
 * It is allowed during an assignment (calibrating is not a settings change) and stays off the admin screen, which has its own control.
 */
export function CalibrationPrompt() {
  const queryClient = useQueryClient();
  const status = useVisionStatus();
  const { pathname } = useLocation();
  const [dismissedView, setDismissedView] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [busy, setBusy] = useState(false);

  const snapshot = status.data;
  const running = snapshot?.status === 'running';
  const calibration = snapshot?.observation?.result.calibration;
  const ready = calibration?.status === 'ready';

  // Reset during render, like ReminderHost does for its baseline.
  if (!running && dismissedView !== null) setDismissedView(null);
  if ((!running || ready) && started) setStarted(false);

  const collecting = calibration?.status === 'collecting';
  const visible = running && !ready && pathname !== '/settings/admin'
    && dismissedView !== snapshot.view && (!collecting || started);
  if (!visible) return null;

  async function calibrate() {
    setBusy(true);
    try {
      setStarted(true);
      queryClient.setQueryData(visionStatusKey, await calibrateVision());
      void queryClient.invalidateQueries({ queryKey: deskKeys.state });
    } catch (error) {
      setStarted(false);
      notifyError(error instanceof ApiError && error.status === 409 ? 'Start the camera first.' : errorMessage(error));
    } finally { setBusy(false); }
  }

  return <Modal open onClose={() => setDismissedView(snapshot.view)} title="Calibrate your posture first"
    description="Sit upright, look ahead and press Calibrate. Hold still for a few seconds. Posture works without it, but it’s more accurate after.">
    <p className="mb-5 min-h-6 text-sm tabular-nums" role="status">
      {collecting ? `Collecting: ${calibration.frames} of ${calibration.required} good frames` : ''}
    </p>
    <div className="flex flex-wrap justify-end gap-3">
      <Button variant="secondary" touch onClick={() => setDismissedView(snapshot.view)}>Later</Button>
      <Button touch disabled={busy || collecting} onClick={() => void calibrate()}><ScanLine aria-hidden />Calibrate now</Button>
    </div>
  </Modal>;
}
