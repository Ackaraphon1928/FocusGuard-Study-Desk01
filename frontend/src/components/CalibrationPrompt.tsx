import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../lib/api';
import { errorMessage } from '../lib/format';
import { deskKeys, useVisionStatus, visionStatusKey } from '../lib/queries';
import { notifyError } from '../lib/toast';
import { calibrateVision } from '../lib/vision-api';
import { ReminderCard } from './console';

const BODY = 'Sit upright, look ahead and press Calibrate. Hold still for a few seconds. Posture works without it, but it’s more accurate after.';

/**
 * A card recommending a posture calibration while the camera runs and none exists. It is not a dialog: it sits under the header,
 * below every alert, toast and evidence notice, and never takes focus or blocks the page. It is allowed during an assignment
 * (calibrating is not a settings change) and stays off the admin screen, which has its own control.
 * "Later" hides it until the camera is stopped and started again or the view changes.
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
  const collecting = calibration?.status === 'collecting';

  // Reset during render, like ReminderHost does for its baseline.
  if (!running && dismissedView !== null) setDismissedView(null);
  if ((!running || ready) && started) setStarted(false);

  // Wait for the first observation: a saved calibration is restored with it, and the card must not flash before then.
  const known = calibration !== undefined || started;
  const visible = running && known && !ready && pathname !== '/settings/admin'
    && dismissedView !== snapshot.view && (!collecting || started);
  if (!visible) return null;

  async function calibrate() {
    setBusy(true);
    setStarted(true);
    try {
      queryClient.setQueryData(visionStatusKey, await calibrateVision());
      void queryClient.invalidateQueries({ queryKey: deskKeys.state });
    } catch (error) {
      setStarted(false);
      notifyError(error instanceof ApiError && error.status === 409 ? 'Start the camera first.' : errorMessage(error));
    } finally { setBusy(false); }
  }

  const waiting = started && calibration === undefined; // the camera has not reported the new calibration yet
  return <div className="fixed inset-x-4 top-[3.75rem] z-30 flex justify-center sm:inset-x-auto sm:top-[4.5rem] sm:right-6 sm:w-[26rem] sm:justify-end">
    <ReminderCard className="w-full" kind="calibrate" title="Calibrate your posture first"
      body={collecting ? `Collecting: ${calibration.frames} of ${calibration.required} good frames` : BODY}
      actionLabel="Calibrate now" actionDisabled={busy || collecting || waiting} onAction={() => void calibrate()}
      secondaryLabel="Later" onSecondary={() => setDismissedView(snapshot.view)} />
  </div>;
}
