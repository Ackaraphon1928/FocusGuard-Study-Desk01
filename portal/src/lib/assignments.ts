import type {
  ActivityLabel, AssignmentKind, AssignmentListItem, AssignmentState, HandinMethod, LedgerCategory, LedgerTotals, UnverifiedReason,
} from '../client';
import { formatClock, formatDay } from './time';

export const RUNNING_STATES: ReadonlySet<AssignmentState> = new Set<AssignmentState>(['ACTIVE', 'PAUSED']);
export const TERMINAL_STATES: ReadonlySet<AssignmentState> = new Set<AssignmentState>(['ACCEPTED', 'FINISHED', 'CANCELLED']);

/** The generated types mark `state` optional because the schema has a default; an assignment without one is SCHEDULED. */
export const stateOf = (item: { state?: AssignmentState }): AssignmentState => item.state ?? 'SCHEDULED';

export const isRunning = (state: AssignmentState) => RUNNING_STATES.has(state);
export const isTerminal = (state: AssignmentState) => TERMINAL_STATES.has(state);

/** Where a row in a list leads: edit before it starts, the live view while it runs, the report otherwise. */
export function assignmentPath(id: string, state: AssignmentState): string {
  if (state === 'SCHEDULED') return `/assignments/${id}/edit`;
  if (isRunning(state)) return `/assignments/${id}/live`;
  return `/assignments/${id}`;
}

export const kindLabel = (kind: AssignmentKind) => (kind === 'study_block' ? 'Study block' : 'Homework');

export const HANDIN_LABELS: Record<HandinMethod, string> = {
  photo: 'Photo at the desk',
  file: 'File upload',
  mark_done: 'Mark as done',
};

export const LEDGER_ORDER = ['on_task', 'screen', 'off_task', 'break', 'unverified', 'paused', 'offline'] as const satisfies readonly LedgerCategory[];

/** Same category order, labels and colours as the Console ledger (WP04). */
export const LEDGER_LABELS: Record<LedgerCategory, string> = {
  on_task: 'on task', screen: 'screen', off_task: 'off task', break: 'break',
  unverified: 'unverified', paused: 'paused', offline: 'offline',
};

export const LEDGER_CLASSES: Record<LedgerCategory, string> = {
  on_task: 'bg-ledger-task', screen: 'bg-ledger-screen', off_task: 'bg-ledger-off', break: 'bg-ledger-break',
  unverified: 'bg-ledger-unverified', paused: 'bg-ledger-paused', offline: 'bg-ledger-offline',
};

const REASON_TEXT: Record<UnverifiedReason, string> = {
  no_check: 'No check yet',
  camera_moving: 'Camera was turning',
  camera_dark: "Camera couldn't see",
  no_person_seen: 'Nobody in view',
  model_unknown: 'Posture unclear',
  sensors_stale: 'Camera not reporting',
  lock_violation: 'A setting change was blocked',
  unclear: "Couldn't tell",
  budget_exhausted: 'Daily AI checks used up',
  ai_unavailable: 'AI check unavailable',
  chair_unavailable: 'Chair says nobody is sitting',
};

export const reasonText = (reason: UnverifiedReason) => REASON_TEXT[reason];

export const ACTIVITY_TEXT: Record<ActivityLabel, string> = {
  WRITING: 'Writing',
  READING: 'Reading',
  SCREEN_WORK: 'Screen work (content not checked)',
  PHONE_IN_USE: 'Phone in use',
  HEAD_DOWN: 'Head down',
  OTHER: 'Something else',
  UNCLEAR: 'Couldn’t tell',
};

export type LedgerSeconds = Record<LedgerCategory, number>;

export function ledgerSeconds(totals: LedgerTotals | null | undefined): LedgerSeconds {
  const result = {} as LedgerSeconds;
  for (const category of LEDGER_ORDER) {
    const raw = totals?.seconds[category];
    result[category] = typeof raw === 'number' && Number.isFinite(raw) && raw > 0 ? raw : 0;
  }
  return result;
}

/** Seconds of the assignment itself: everything except paused and offline. */
export function workedSeconds(totals: LedgerTotals | null | undefined): number {
  const seconds = ledgerSeconds(totals);
  return seconds.on_task + seconds.screen + seconds.off_task + seconds.break + seconds.unverified;
}

export const formatMinutes = (seconds: number) => (seconds < 60 ? '< 1 min' : `${Math.round(seconds / 60)} min`);

export function ledgerAriaLabel(totals: LedgerTotals | null | undefined): string {
  const seconds = ledgerSeconds(totals);
  const parts = LEDGER_ORDER.filter(category => seconds[category] > 0).map(category => `${formatMinutes(seconds[category])} ${LEDGER_LABELS[category]}`);
  return parts.length > 0 ? parts.join(', ') : 'No time recorded yet';
}

/** "Homework · 17:00–20:00" or "Study block · from 20:00 · seen 17:05". */
export function assignmentSubline(item: AssignmentListItem, timezone: string, showDay = false): string {
  const day = showDay ? `${formatDay(item.start_after, timezone)} ` : '';
  const window = item.kind === 'homework'
    ? `${day}${formatClock(item.start_after, timezone)}–${formatClock(item.due_by, timezone)}`
    : `${showDay ? `${formatDay(item.start_after, timezone)} ` : ''}from ${formatClock(item.start_after, timezone)}`;
  const seen = item.seen_at ? ` · seen ${formatClock(item.seen_at, timezone)}` : '';
  return `${kindLabel(item.kind)} · ${window}${seen}`;
}

