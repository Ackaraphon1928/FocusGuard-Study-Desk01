import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useVisionStatus } from '../lib/queries';
import { ReminderCard } from './console';

const BODY = 'Open the calibrate page to enter the desk PIN and calibrate your neutral posture. Posture works without it, but it’s more accurate after.';

/**
 * A card recommending a posture calibration while the camera runs and none exists. It is not a dialog: it sits under the header,
 * below every alert, toast and evidence notice, and never takes focus or blocks the page. Clicking "Calibrate now" opens the
 * dedicated `/calibrate` page so the user can enter the desk PIN and trigger calibration themselves without auto-collecting frames.
 * "Later" hides it until the camera is stopped and started again or the view changes.
 */
export function CalibrationPrompt() {
  const status = useVisionStatus();
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const [dismissedView, setDismissedView] = useState<string | null>(null);

  const snapshot = status.data;
  const running = snapshot?.status === 'running';
  const calibration = snapshot?.observation?.result.calibration;
  const ready = calibration?.status === 'ready';
  const collecting = calibration?.status === 'collecting';

  // Reset during render, like ReminderHost does for its baseline.
  if (!running && dismissedView !== null) setDismissedView(null);

  // Wait for the first observation: a saved calibration is restored with it, and the card must not flash before then.
  const known = calibration !== undefined;
  const visible = running && known && !ready && !collecting
    && pathname !== '/settings/admin' && pathname !== '/calibrate'
    && dismissedView !== snapshot.view;
  if (!visible) return null;

  return <div className="fixed inset-x-4 top-[3.75rem] z-30 flex justify-center sm:inset-x-auto sm:top-[4.5rem] sm:right-6 sm:w-[26rem] sm:justify-end">
    <ReminderCard className="w-full" kind="calibrate" title="Calibrate your posture first"
      body={BODY}
      actionLabel="Calibrate now" onAction={() => { void navigate('/calibrate', { state: { from: `${pathname}${search}` } }); }}
      secondaryLabel="Later" onSecondary={() => setDismissedView(snapshot.view)} />
  </div>;
}
