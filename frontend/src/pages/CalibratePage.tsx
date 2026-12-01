import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Camera, CameraOff, Eye, EyeOff, Lock, ScanLine, Unlock } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { Link, useLocation } from 'react-router-dom';
import { Badge, Button, buttonClasses, Card, ErrorNotice, LoadingState, type BadgeTone } from '../components/console';
import { AdminPinGate } from '../components/settings/AdminPinGate';
import { FormSection } from '../components/settings/fields';
import { SegmentedControl } from '../components/settings/SegmentedControl';
import { ApiError } from '../lib/api';
import { clearAdminUnlocked, useAdminUnlocked } from '../lib/assignments';
import { errorMessage, formatNumber } from '../lib/format';
import { deskKeys, useAssignments, usePairing, useVisionStatus, visionStatusKey } from '../lib/queries';
import { notifyError, notifySuccess } from '../lib/toast';
import { calibrateVision, setVisionPreview, setVisionView, startVision, stopVision } from '../lib/vision-api';
import type { VisionSnapshot } from '../lib/vision/protocol';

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
  if (snapshot.status !== 'running') return 'Start the camera first, then press Start calibration when you are ready.';
  if (calibration?.status === 'ready') return 'Calibrated. Recalibrate after you move the camera or change your seat.';
  if (calibration?.status === 'collecting') return `Collecting: ${calibration.frames} of ${calibration.required} good frames.`;
  return 'Not calibrated yet.';
}

type BackTarget = { to: string; label: string };

function resolveBackTarget(from: unknown): BackTarget {
  if (typeof from !== 'string' || !from.startsWith('/') || from.startsWith('//')) {
    return { to: '/desk', label: 'My desk' };
  }
  const pathname = from.split(/[?#]/)[0] ?? '/';
  if (pathname === '/calibrate' || pathname.startsWith('/calibrate/') || pathname === '/settings/calibrate') {
    return { to: '/desk', label: 'My desk' };
  }
  if (pathname === '/home') return { to: from, label: 'Home' };
  if (pathname === '/desk') return { to: from, label: 'My desk' };
  if (pathname === '/history') return { to: from, label: 'History' };
  if (pathname.startsWith('/history/')) return { to: from, label: 'Session' };
  if (pathname === '/sensors') return { to: from, label: 'Desk & sensors' };
  if (pathname === '/settings') return { to: from, label: 'Settings' };
  if (pathname === '/settings/admin') return { to: from, label: 'Admin' };
  if (pathname.startsWith('/assignments/')) return { to: from, label: 'Assignment' };
  if (pathname === '/guardian-view') return { to: from, label: 'What my guardian sees' };
  return { to: from, label: 'Back' };
}

function CalibrateWorkspace({ locked, back }: { locked: boolean; back: BackTarget }) {
  const queryClient = useQueryClient();
  const status = useVisionStatus();
  const [busy, setBusy] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const previewOwned = useRef(false);
  const prevCalibrationRef = useRef<string | undefined>(undefined);

  // Only turn the preview off on leave/hide if the user explicitly enabled it on this screen.
  useEffect(() => {
    const off = () => {
      if (!previewOwned.current) return;
      previewOwned.current = false;
      void setVisionPreview(false, true).catch(() => {});
    };
    window.addEventListener('pagehide', off);
    return () => {
      window.removeEventListener('pagehide', off);
      off();
    };
  }, []);

  const snapshot = status.data;
  const calibration = snapshot?.observation?.result.calibration;
  const calibrationStatus = calibration?.status;

  useEffect(() => {
    if (prevCalibrationRef.current === 'collecting' && calibrationStatus === 'ready') {
      notifySuccess('Posture calibrated.');
    }
    prevCalibrationRef.current = calibrationStatus;
  }, [calibrationStatus]);

  async function run(name: string, request: () => Promise<VisionSnapshot>, describe: (error: unknown) => string = errorMessage) {
    setBusy(name);
    try {
      queryClient.setQueryData(visionStatusKey, await request());
      void queryClient.invalidateQueries({ queryKey: deskKeys.state });
    } catch (error) {
      const stuck = error instanceof ApiError && error.status === 409;
      notifyError(describe(error), stuck ? undefined : { label: 'Try again', onAction: () => { void run(name, request, describe); } });
    } finally {
      setBusy(null);
    }
  }

  async function calibrate() {
    setBusy('calibrate');
    setStarted(true);
    try {
      queryClient.setQueryData(visionStatusKey, await calibrateVision());
      void queryClient.invalidateQueries({ queryKey: deskKeys.state });
    } catch (error) {
      setStarted(false);
      const stuck = error instanceof ApiError && error.status === 409;
      notifyError(
        stuck ? 'Start the camera first.' : errorMessage(error),
        stuck ? undefined : { label: 'Try again', onAction: () => { void calibrate(); } },
      );
    } finally {
      setBusy(null);
    }
  }

  function togglePreview(enabled: boolean) {
    previewOwned.current = enabled;
    void run('preview', () => setVisionPreview(enabled));
  }

  const running = snapshot?.status === 'running' || snapshot?.status === 'loading';
  const cameraOn = snapshot?.status === 'running';
  const preview = Boolean(snapshot?.previewEnabled);
  const words = snapshot ? statusWords(snapshot) : null;
  const collecting = calibrationStatus === 'collecting';
  const calibrated = calibrationStatus === 'ready';
  const requiredFrames = calibration?.required ?? 0;
  const collectedFrames = calibration?.frames ?? 0;
  const progressPercent = requiredFrames > 0 ? Math.min(100, Math.round((collectedFrames / requiredFrames) * 100)) : 0;

  if (started && (collecting || !cameraOn)) setStarted(false);

  return (
    <div className="space-y-6">
      <FormSection title="Camera and view" description="Check that the camera is running and matches where it sits on your desk.">
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-3">
            {words
              ? <Badge tone={words.tone}>{words.label}</Badge>
              : <Badge tone="muted">{status.isError ? 'Status unavailable' : 'Checking…'}</Badge>}
            {cameraOn && (
              <span className="text-sm tabular-nums text-muted-strong">
                {formatNumber(snapshot.fps, 1)} frames per second{snapshot.delegate ? ` · ${snapshot.delegate}` : ''}
              </span>
            )}
          </div>
          {snapshot?.error && <ErrorNotice tone="danger">{snapshot.error}</ErrorNotice>}
          <div className="flex flex-wrap gap-3">
            {running ? (
              <Button
                variant="secondary"
                touch
                disabled={busy !== null || locked}
                onClick={() => void run('stop', () => stopVision())}
              >
                <CameraOff aria-hidden />Stop camera
              </Button>
            ) : (
              <Button
                touch
                disabled={busy !== null || locked}
                onClick={() => void run('start', () => startVision({ camera_index: snapshot?.cameraIndex ?? 0, view: snapshot?.view ?? 'front' }))}
              >
                <Camera aria-hidden />Start camera
              </Button>
            )}
          </div>
          <div className="border-t border-line pt-5">
            <p className="m-0 text-sm font-medium">View</p>
            <SegmentedControl
              className="mt-2"
              label="Camera view"
              value={snapshot?.view ?? 'front'}
              options={viewOptions}
              disabled={busy !== null || !snapshot || locked}
              onChange={view => void run('view', () => setVisionView(view))}
            />
            <p className="mt-2 max-w-prose text-xs leading-5 text-muted-strong">
              Front: the camera faces you, with your head and shoulders in view. Side: the camera sees you from the side. Changing the view clears your calibration.
            </p>
          </div>
        </div>
      </FormSection>

      <FormSection
        title="Neutral posture calibration"
        description="Sit upright in your normal study posture, look at your work, and hold still. Press Start calibration when you’re ready."
      >
        <div className="space-y-4">
          <p className="m-0 text-sm tabular-nums text-ink" role="status">
            {started && !collecting && cameraOn
              ? 'Starting calibration… Hold still in your normal study posture.'
              : snapshot ? calibrationWords(snapshot) : 'Checking camera status…'}
          </p>
          {collecting && requiredFrames > 0 && (
            <div
              role="progressbar"
              aria-label="Calibration progress"
              aria-valuemin={0}
              aria-valuemax={requiredFrames}
              aria-valuenow={collectedFrames}
              className="h-2.5 w-full overflow-hidden rounded-full bg-sage-light"
            >
              <div
                className="h-full rounded-full bg-pine transition-[width] duration-200"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              touch
              disabled={busy !== null || collecting || started}
              onClick={() => void calibrate()}
            >
              <ScanLine aria-hidden />
              {collecting || started ? 'Calibrating…' : calibrated ? 'Recalibrate posture' : 'Start calibration'}
            </Button>
            {calibrated && !started && (
              <Link to={back.to} className={buttonClasses({ variant: 'secondary', touch: true })}>
                {back.label === 'Back' ? 'Back' : `Back to ${back.label}`}
              </Link>
            )}
          </div>
        </div>
      </FormSection>

      <FormSection
        title="Local preview"
        description="Optional on-desk preview to help you aim the camera. Never saved or sent, and turns off when you leave."
      >
        <div className="space-y-4">
          {cameraOn ? (
            <div>
              {preview ? (
                <Button variant="secondary" touch disabled={busy !== null} onClick={() => togglePreview(false)}>
                  <EyeOff aria-hidden />Hide preview
                </Button>
              ) : (
                <Button variant="secondary" touch disabled={busy !== null || locked} onClick={() => togglePreview(true)}>
                  <Eye aria-hidden />Show preview
                </Button>
              )}
            </div>
          ) : (
            <p className="m-0 text-sm text-muted-strong">Start the camera above if you want to check the preview.</p>
          )}
          {preview && cameraOn && (
            <div className="overflow-hidden rounded-xl border border-line bg-canvas">
              <img src="/api/vision/preview.mjpeg" alt="Local camera preview with posture outline" className="block h-auto w-full" />
            </div>
          )}
        </div>
      </FormSection>
    </div>
  );
}

export function CalibratePage() {
  const location = useLocation();
  const pairing = usePairing();
  const assignments = useAssignments();
  const adminUnlocked = useAdminUnlocked();

  const back = resolveBackTarget((location.state as { from?: unknown } | null)?.from);
  const checkingAccess = (pairing.isLoading && !pairing.disabled && pairing.data === undefined)
    || (pairing.data?.pin_set === true && !adminUnlocked && assignments.isLoading);
  const accessError = pairing.isError && !pairing.disabled && pairing.data === undefined;
  const requiresPin = pairing.data?.pin_set === true && !adminUnlocked && !assignments.locked;

  return (
    <div className="space-y-6">
      <Link to={back.to} className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-pine no-underline hover:underline">
        <ArrowLeft aria-hidden className="size-4" />{back.label}
      </Link>
      <div>
        <h1 className="font-display text-3xl font-bold tracking-tight">Calibrate posture</h1>
        <p className="mt-2 text-sm text-muted-strong">Set your neutral upright baseline before studying.</p>
      </div>
      {checkingAccess ? (
        <LoadingState variant="card" message="Checking admin access…" />
      ) : accessError ? (
        <ErrorNotice
          action={
            <Button variant="secondary" className="min-h-11" onClick={() => { void pairing.refetch(); }}>
              Retry
            </Button>
          }
        >
          Could not check admin access.
        </ErrorNotice>
      ) : requiresPin ? (
        <AdminPinGate
          locked={assignments.locked}
          description="Enter the 6-digit desk PIN to unlock posture calibration."
        />
      ) : (
        <>
          {pairing.data?.pin_set === false && !assignments.locked && (
            <ErrorNotice
              tone="info"
              action={
                <Link to="/setup" className={buttonClasses({ variant: 'secondary', className: 'min-h-11' })}>
                  Set up desk PIN
                </Link>
              }
            >
              No desk PIN is set yet.
            </ErrorNotice>
          )}
          {pairing.data?.pin_set === true && adminUnlocked && (
            <Card className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
              <div className="flex items-center gap-2.5 text-sm font-medium text-ink">
                <Unlock aria-hidden className="size-4 shrink-0 text-pine" />
                <span>Admin unlocked</span>
              </div>
              <Button variant="ghost" className="min-h-11" onClick={clearAdminUnlocked}>
                <Lock aria-hidden />Lock
              </Button>
            </Card>
          )}
          {assignments.locked && (
            <ErrorNotice tone="warning">
              Camera controls are locked while an assignment is running. You can still calibrate your posture.
            </ErrorNotice>
          )}
          <CalibrateWorkspace locked={assignments.locked} back={back} />
        </>
      )}
    </div>
  );
}
