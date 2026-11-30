import { useCallback } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { LucideIcon } from 'lucide-react';
import { Bell, Camera, Cloud, Cpu, Database, Mic, Move, Sofa, Thermometer } from 'lucide-react';
import { api } from './api';
import { formatTime } from './format';
import { REMINDER_COPY } from './reminders';
import { rotationRate } from './studyConditions';
import { useToast } from './toast';
import { useDeskMutation } from './queries';
import type { ChairSnapshot, ControlAction, DeskEvent, DeskState, Posture, Sensors, StudySession, TrackerState } from './types';
import type { DeviceStatus } from '../components/console';

/** Below this the chair battery reads "Low". Initial and unmeasured (21700 Li-ion), per D18. */
export const LOW_BATTERY_V = 3.4;
/** Display-only: a chair reading at or above either value is shown as "Moving". Not a measured threshold. */
export const MOVING_GYRO_DPS = 3;
export const MOVING_ACCEL_G = 0.05;

// ---------------------------------------------------------------- time words

/** h:mm:ss, e.g. 0:42:10. Missing or negative input reads 0:00:00. */
export function formatClock(seconds: number | null | undefined): string {
  const n = Math.max(0, Math.floor(Number.isFinite(seconds ?? NaN) ? (seconds as number) : 0));
  const h = Math.floor(n / 3600);
  const m = Math.floor((n % 3600) / 60);
  const s = n % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

/** m:ss, for short countdowns such as the time left on a break. */
export function formatCountdown(seconds: number | null | undefined): string {
  const n = Math.max(0, Math.ceil(Number.isFinite(seconds ?? NaN) ? (seconds as number) : 0));
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
}

/** "32 min", "1 h 05 min", "Under a minute". */
export function sittingText(seconds: number): string {
  const n = Math.max(0, Math.floor(seconds));
  if (n < 60) return 'Under a minute';
  const minutes = Math.floor(n / 60);
  return minutes >= 60 ? `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')} min` : `${minutes} min`;
}

/** How long ago `value` was, relative to the desk's own clock (`now`). Null when either is unusable. */
export function ageText(value: string | null | undefined, now: string | null | undefined): string | null {
  if (!value || !now) return null;
  const seconds = (Date.parse(now) - Date.parse(value)) / 1000;
  if (!Number.isFinite(seconds)) return null;
  const n = Math.max(0, Math.round(seconds));
  if (n < 60) return `${n} s ago`;
  if (n < 3600) return `${Math.floor(n / 60)} min ago`;
  return `${Math.floor(n / 3600)} h ago`;
}

// ------------------------------------------------------------------- session

export type LiveSession = StudySession & { state: 'ACTIVE' | 'PAUSED' | 'BREAK' };

/** The session that is running, or null (no session, or one that has ended). */
export function liveSession(session: StudySession | null | undefined): LiveSession | null {
  return session && session.state !== 'ENDED' ? (session as LiveSession) : null;
}

/** The session state in words, as the student reads it. */
export function sessionHeadline(session: StudySession | null | undefined): string {
  const live = liveSession(session);
  if (!live) return 'Not studying right now';
  if (live.state === 'ACTIVE') return `Studying · ${formatClock(live.elapsed_seconds)}`;
  if (live.state === 'BREAK') return `On a break · ${Math.max(1, Math.ceil((live.break_remaining_seconds ?? 0) / 60))} min left`;
  return live.pause_reason === 'away' ? 'Paused (you stepped away)' : 'Paused';
}

/** "Next break in 13 min" (ACTIVE) or "Break ends in 1:42" (BREAK); null when there's nothing to say. */
export function breakLine(session: StudySession | null | undefined): string | null {
  const live = liveSession(session);
  if (!live) return null;
  if (live.state === 'BREAK') return `Break ends in ${formatCountdown(live.break_remaining_seconds)}`;
  if (live.state !== 'ACTIVE' || live.break_due_in_seconds == null) return null;
  return live.break_due_in_seconds <= 0 ? 'A break is due' : `Next break in ${Math.ceil(live.break_due_in_seconds / 60)} min`;
}

const CONTROL_VERBS: Record<ControlAction, string> = {
  start: 'start the session',
  pause: 'pause the session',
  resume: 'resume the session',
  end: 'end the session',
  break: 'start the break',
  finish_break: 'end the break',
};

/** POST /api/control. Failures are a toast with Retry; success shows nothing (the screen changing is the confirmation). */
export function useDeskControl() {
  const mutation = useDeskMutation<ControlAction, DeskState>(action => api<DeskState>('/control', { method: 'POST', body: JSON.stringify({ action }) }));
  const { notifyError } = useToast();
  const { mutateAsync } = mutation;
  const run = useCallback(async function run(action: ControlAction): Promise<void> {
    try {
      await mutateAsync(action);
    } catch {
      notifyError(`Couldn’t ${CONTROL_VERBS[action]}. The desk service didn’t answer.`, { label: 'Retry', onAction: () => { void run(action); } });
    }
  }, [mutateAsync, notifyError]);
  return { run, pending: mutation.isPending };
}

// --------------------------------------------------------------------- chair

export type ChairView =
  | { kind: 'ok'; simulated: boolean }
  | { kind: 'connecting' }
  | { kind: 'down'; chair: ChairSnapshot }
  | { kind: 'off' };

/** What to tell the student about the chair. Demo mode simulates it, whatever the adapter says. */
export function chairView(state: DeskState): ChairView {
  if (state.mode === 'demo') return { kind: 'ok', simulated: true };
  const chair = state.chair;
  if (!chair || chair.status === 'disabled') return { kind: 'off' };
  if (chair.status === 'connected') return { kind: 'ok', simulated: false };
  if (chair.status === 'starting' || chair.status === 'connecting') return { kind: 'connecting' };
  return { kind: 'down', chair };
}

export function batteryVolts(millivolts: number | null | undefined): number | null {
  return millivolts == null || !Number.isFinite(millivolts) || millivolts <= 0 ? null : millivolts / 1000;
}

export function formatVolts(millivolts: number | null | undefined): string | null {
  const volts = batteryVolts(millivolts);
  return volts === null ? null : `${volts.toFixed(2)} V`;
}

export function batteryIsLow(millivolts: number | null | undefined): boolean {
  const volts = batteryVolts(millivolts);
  return volts !== null && volts < LOW_BATTERY_V;
}

export type Movement = { kind: 'moving' | 'still' | 'none'; label: string };

/**
 * Still / moving from the chair's movement fields (gyro rotation rate, dynamic acceleration).
 * The chair reports movement only while someone sits and moves. No fields here means no data; the chair card
 * reads that silence as "Still" only while the connected chair says someone is sitting.
 */
export function chairMovement(sensors: Pick<Sensors, 'gyro_x' | 'gyro_y' | 'gyro_z' | 'accel_dyn_g'>): Movement {
  const rate = rotationRate(sensors);
  const dynamic = sensors.accel_dyn_g;
  if (rate == null && dynamic == null) return { kind: 'none', label: 'No movement data' };
  const moving = (rate ?? 0) >= MOVING_GYRO_DPS || (dynamic ?? 0) >= MOVING_ACCEL_G;
  return moving ? { kind: 'moving', label: 'Moving' } : { kind: 'still', label: 'Still' };
}

export function occupancyWords(occupied: Sensors['occupied']): string {
  return occupied === 1 ? 'Someone is sitting' : occupied === 0 ? 'Empty' : 'No reading';
}

// ------------------------------------------------------------ posture / room

export function cameraIsTurning(state: DeskState): boolean {
  return state.vision_runtime?.cameraMoving === true;
}

/** One calm sentence under the posture chip, or null. */
export function postureContext(state: DeskState): string | null {
  const { sensors, session } = state;
  if (cameraIsTurning(state)) return 'Camera is turning to find you. No reminders until it settles.';
  if (sensors.posture === 'UNKNOWN') return sensors.vision_available ? 'The desk isn’t sure. No reminders while that lasts.' : 'The camera isn’t reporting right now.';
  const percent = liveSession(session)?.good_posture_percent;
  if (percent != null && Number.isFinite(percent) && sensors.posture !== 'NO_PERSON') return `Good posture for ${Math.round(percent)}% of this session`;
  return null;
}

export function isRealPosture(posture: Posture): boolean {
  return posture === 'GOOD' || posture === 'SLOUCH' || posture === 'LEAN_FORWARD' || posture === 'LEAN_LEFT_RIGHT';
}

/** A number as text with fixed digits; null for missing or non-finite (never 0). */
export function readingText(value: number | null | undefined, digits = 0): string | null {
  return value == null || !Number.isFinite(value) ? null : value.toFixed(digits);
}

/** The newest `limit` reminder events (the ones the Console turns into reminder cards), newest first. */
export function recentReminders(events: DeskEvent[], limit = 5): DeskEvent[] {
  const time = (event: DeskEvent) => { const value = Date.parse(event.timestamp); return Number.isNaN(value) ? -Infinity : value; };
  return events.filter(event => event.event_type in REMINDER_COPY).sort((a, b) => time(b) - time(a)).slice(0, limit);
}

// ----------------------------------------------------------- vision (status)

interface VisionStatusBody { status?: unknown; observation?: { result?: { calibration?: { status?: unknown } } | null } | null }

export type Calibration = 'ready' | 'collecting' | 'needed';

/** Whether the posture baseline is saved. Null when the camera reports nothing about it. */
export function calibrationOf(body: VisionStatusBody | undefined): Calibration | null {
  const status = body?.observation?.result?.calibration?.status;
  return status === 'ready' || status === 'collecting' || status === 'needed' ? status : null;
}

/** The camera pipeline's own status (GET /api/vision/status); only the calibration is read from it. */
export function useVisionStatus(enabled: boolean) {
  return useQuery({
    queryKey: ['focusguard', 'vision-status'] as const,
    queryFn: ({ signal }) => api<VisionStatusBody>('/vision/status', { signal }),
    enabled,
    refetchInterval: 3000,
    staleTime: 2000,
    retry: false,
  });
}

// ------------------------------------------------------------- device rows

export interface DeviceRowData {
  id: string;
  icon: LucideIcon;
  name: string;
  status: DeviceStatus;
  statusLabel?: string;
  detail?: string;
  hint?: string;
}

const SIMULATED = 'Simulated';

function join(parts: Array<string | null | undefined | false>): string {
  return parts.filter((part): part is string => typeof part === 'string' && part !== '').join(' · ');
}

function simulatedPart(state: DeskState, deviceId: string): boolean {
  const device = state.devices.find(entry => entry.id === deviceId);
  return device ? device.simulated : state.mode === 'demo';
}

const trackerWords: Record<TrackerState, string> = {
  IDLE: 'Waiting', TRACKING: 'Following you', SETTLING: 'Settling', CENTERED: 'Centred on you', LOST: 'Looking for you',
};

const chairDownLabels: Record<string, string> = { bridge_offline: 'Not reporting', unreachable: 'Unreachable', error: 'Error', misconfigured: 'Needs setup' };
const chairDownHints: Record<string, string> = {
  bridge_offline: 'The chair bridge on the Pi isn’t running. Restart the desk, or ask an adult to check the chair service.',
};

function chairRow(state: DeskState): DeviceRowData {
  const base = { id: 'chair', icon: Sofa, name: 'Smart Chair' } as const;
  const view = chairView(state);
  const device = state.devices.find(entry => entry.id === 'chair');
  const seen = ageText(device?.last_seen, state.now);
  if (view.kind === 'off') return { ...base, status: 'off', statusLabel: 'Not set up', detail: 'No chair connected. Presence uses the camera alone.' };
  if (view.kind === 'connecting') return { ...base, status: 'warning', statusLabel: 'Connecting', detail: 'Waiting for the chair link to come up.' };
  if (view.kind === 'down') {
    const { chair } = view;
    const since = chair.connecting_since == null ? null : `since ${formatTime(chair.connecting_since * 1000)}`;
    return {
      ...base, status: 'error', statusLabel: chairDownLabels[chair.status] ?? 'Not reporting',
      detail: join([chair.error ?? 'The chair link isn’t working', since]),
      hint: chair.hint ?? chairDownHints[chair.status] ?? 'Presence uses the camera until the chair reports again.',
    };
  }
  const chair = state.chair;
  const low = view.simulated ? false : batteryIsLow(chair?.battery_mv);
  const volts = view.simulated ? null : formatVolts(chair?.battery_mv);
  const lost = chair?.movement_batches_lost ?? 0;
  return {
    ...base,
    status: low ? 'warning' : 'ok',
    statusLabel: low ? 'Battery low' : undefined,
    detail: join([view.simulated && SIMULATED, view.simulated ? occupancyWords(state.sensors.occupied) : `Connected · ${occupancyWords(state.sensors.occupied).toLowerCase()}`, seen && `seen ${seen}`, volts]),
    hint: join([low && 'Charge the chair battery soon.', lost > 0 && `${lost} movement ${lost === 1 ? 'batch' : 'batches'} lost.`]) || undefined,
  };
}

/** A Pi sensor from `hardware.parts` (dht11, mic) with its latest values. */
function sensorRow(state: DeskState, id: 'dht11' | 'mic', icon: LucideIcon, name: string, deviceId: string, values: string | null, privacy?: string): DeviceRowData {
  const part = state.hardware.parts[id];
  const simulated = simulatedPart(state, deviceId);
  const seen = ageText(state.devices.find(entry => entry.id === deviceId)?.last_seen, state.now);
  if (state.mode !== 'demo') {
    if (!part || part.status === 'disabled' || part.status === 'stand_in') return { id, icon, name, status: 'off', statusLabel: 'Not set up', detail: 'No sensor connected to this desk.' };
    if (part.status === 'unavailable') return { id, icon, name, status: 'error', statusLabel: 'Not reporting', detail: part.error ?? 'The sensor didn’t answer.' };
  }
  if (values === null) return { id, icon, name, status: 'warning', statusLabel: 'No reading', detail: join([simulated && SIMULATED, 'No reading yet']) };
  return { id, icon, name, status: 'ok', detail: join([simulated && SIMULATED, values, seen && `read ${seen}`]), hint: privacy };
}

function cameraRow(state: DeskState, calibration: Calibration | null): DeviceRowData {
  const { sensors, vision_runtime: runtime } = state;
  const base = { id: 'vision', icon: Camera, name: 'Camera and posture model' } as const;
  const simulated = state.vision_source === 'simulated';
  const runtimeStatus = typeof runtime?.status === 'string' ? runtime.status : null;
  const view = runtime?.view === 'side' ? 'Side view' : runtime?.view === 'front' ? 'Front view' : null;
  const calibrationText = simulated || calibration === null ? null : calibration === 'ready' ? 'Calibrated' : calibration === 'collecting' ? 'Calibrating' : 'Not calibrated';
  const fps = readingText(sensors.fps, 1);
  const detail = join([
    simulated && SIMULATED,
    state.vision_source === 'pc_camera' && 'PC webcam',
    view, fps && `${fps} FPS`, calibrationText, cameraIsTurning(state) && 'turning',
  ]);
  const hint = 'Frames stay on the desk. Posture is the only result kept.';
  if (runtimeStatus === 'error' && !simulated) return { ...base, status: 'error', statusLabel: 'Camera error', detail: detail || 'The camera didn’t start.', hint: 'Check that nothing else is using the camera.' };
  if (sensors.vision_available) return { ...base, status: 'ok', detail: detail || undefined, hint };
  if (runtimeStatus === 'loading') return { ...base, status: 'warning', statusLabel: 'Starting', detail: detail || 'The posture model is loading.', hint };
  if (runtimeStatus === 'running') return { ...base, status: 'warning', statusLabel: 'No picture', detail: detail || 'The camera is on but gives no usable picture.', hint };
  return { ...base, status: 'off', statusLabel: 'Not running', detail: detail || 'The camera isn’t running. Start it in Camera setup.', hint };
}

function servoRow(state: DeskState): DeviceRowData {
  const base = { id: 'servo', icon: Move, name: 'Camera turning (pan servo)' } as const;
  const part = state.hardware.parts.servo;
  const simulated = state.mode === 'demo';
  if (!simulated) {
    if (part?.status === 'unavailable') return { ...base, status: 'error', statusLabel: 'Not working', detail: part.error ?? 'The servo didn’t start.', hint: 'Pan tracking is off; the camera stays at its home view.' };
    if (!part || part.status === 'disabled' || part.status === 'stand_in') return { ...base, status: 'off', statusLabel: 'Not set up', detail: 'No pan servo on this desk. The camera stays at its home view.' };
  }
  if (!state.hardware.tracking.enabled) return { ...base, status: 'off', statusLabel: 'Tracking off', detail: join([simulated && SIMULATED, 'The camera stays at its home view.']) };
  const tracker = state.vision_runtime?.trackerState;
  return { ...base, status: 'ok', statusLabel: 'Tracking', detail: join([simulated && SIMULATED, tracker ? trackerWords[tracker] : 'Follows you left and right', cameraIsTurning(state) && 'posture waits while it turns']) };
}

function buzzerRow(state: DeskState): DeviceRowData {
  const base = { id: 'buzzer', icon: Bell, name: 'Buzzer' } as const;
  const part = state.hardware.parts.buzzer;
  const simulated = state.mode === 'demo';
  if (!simulated) {
    if (part?.status === 'unavailable') return { ...base, status: 'error', statusLabel: 'Not working', detail: part.error ?? 'The buzzer didn’t start.' };
    if (!part || part.status === 'disabled' || part.status === 'stand_in') return { ...base, status: 'off', statusLabel: 'Not set up', detail: 'No buzzer on this desk. Reminders show on screen only.' };
  }
  const enabled = state.settings.buzzer_enabled;
  return { ...base, status: 'ok', statusLabel: enabled ? 'On' : 'Off', detail: join([simulated && SIMULATED, enabled ? 'Beeps with reminders' : 'Sound is off in Settings', state.actuators.buzzer && 'sounding now']) };
}

function storageRow(state: DeskState): DeviceRowData {
  const base = { id: 'storage', icon: Database, name: 'Local storage' } as const;
  const storage = state.health.storage;
  return storage === 'local_sqlite'
    ? { ...base, status: 'ok', statusLabel: 'Saving', detail: 'Saved on this desk only', hint: 'Camera frames and audio are never saved.' }
    : { ...base, status: 'warning', statusLabel: 'Not saving', detail: 'The desk can’t save your history right now.' };
}

function cloudRow(state: DeskState): DeviceRowData {
  const base = { id: 'cloud', icon: Cloud, name: 'Cloud link' } as const;
  const mqtt = state.health.mqtt;
  if (mqtt === 'connected') return { ...base, status: 'ok', statusLabel: 'Connected', detail: 'Desk events only', hint: 'Camera frames and audio never leave the desk.' };
  if (mqtt === 'connecting') return { ...base, status: 'warning', statusLabel: 'Connecting', detail: 'Reaching the message broker.' };
  if (mqtt === 'offline') return { ...base, status: 'warning', statusLabel: 'Offline', detail: 'The desk can’t reach the message broker. Nothing is lost on the desk.' };
  return { ...base, status: 'off', statusLabel: 'Not set up', detail: 'Nothing is sent from this desk.' };
}

function serviceRow(state: DeskState): DeviceRowData {
  const base = { id: 'service', icon: Cpu, name: 'Desk service' } as const;
  return state.health.service === 'degraded'
    ? { ...base, status: 'warning', statusLabel: 'Degraded', detail: 'The desk service reported an error. Some data may be missing.' }
    : { ...base, status: 'ok', statusLabel: 'Running', detail: state.mode === 'demo' ? `${SIMULATED} data` : undefined };
}

/** One row per part of the desk, in display order. */
export function deviceRows(state: DeskState, calibration: Calibration | null = null): DeviceRowData[] {
  const { sensors } = state;
  const temperature = readingText(sensors.temperature_c, 1);
  const humidity = readingText(sensors.humidity_percent);
  const climate = temperature === null && humidity === null ? null : join([temperature === null ? 'Temperature: no reading' : `${temperature} °C`, humidity === null ? 'Humidity: no reading' : `${humidity} %`]);
  const noise = readingText(sensors.noise_dbfs);
  return [
    chairRow(state),
    sensorRow(state, 'dht11', Thermometer, 'Temperature and humidity (DHT11)', 'dht11', climate),
    sensorRow(state, 'mic', Mic, 'Microphone', 'microphone', noise === null ? null : `${noise} dBFS (relative)`, 'Audio is never recorded or sent.'),
    cameraRow(state, calibration),
    servoRow(state),
    buzzerRow(state),
    storageRow(state),
    cloudRow(state),
    serviceRow(state),
  ];
}

/** "All parts working", "2 parts need attention", … */
export function deviceSummary(rows: DeviceRowData[]): string {
  const attention = rows.filter(row => row.status === 'warning' || row.status === 'error').length;
  if (attention > 0) return `${attention} ${attention === 1 ? 'part needs' : 'parts need'} attention`;
  return rows.some(row => row.status === 'off') ? 'Every part that’s set up is working' : 'All parts working';
}
