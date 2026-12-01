import { useSyncExternalStore } from 'react';
import type {
  AssignmentKind,
  AssignmentState,
  AssignmentView,
  HandinMethod,
  LedgerCategory,
  LedgerTotals,
  LiveStatus,
  UnverifiedReason,
} from '../client';
import { ApiError } from './api';
import { errorMessage } from './format';

export const TERMINAL_STATES: ReadonlySet<AssignmentState> = new Set<AssignmentState>([
  'ACCEPTED',
  'FINISHED',
  'CANCELLED',
]);

export const RUNNING_STATES: ReadonlySet<AssignmentState> = new Set<AssignmentState>([
  'ACTIVE',
  'PAUSED',
]);

export const LOCKING_STATES: ReadonlySet<AssignmentState> = new Set<AssignmentState>([
  'ACTIVE',
  'PAUSED',
  'HANDIN_PENDING',
]);

export function isTerminalState(state?: AssignmentState): boolean {
  return state !== undefined && TERMINAL_STATES.has(state);
}

export function isRunningState(state?: AssignmentState): boolean {
  return state !== undefined && RUNNING_STATES.has(state);
}

export function isLockingState(state?: AssignmentState): boolean {
  return state !== undefined && LOCKING_STATES.has(state);
}

export function isNotFoundError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

export const LEDGER_ORDER = [
  'on_task',
  'screen',
  'off_task',
  'break',
  'unverified',
  'paused',
  'offline',
] as const satisfies readonly LedgerCategory[];

export const LEDGER_LABELS: Record<LedgerCategory, string> = {
  on_task: 'on task',
  screen: 'screen',
  off_task: 'off task',
  break: 'break',
  unverified: 'unverified',
  paused: 'paused',
  offline: 'offline',
};

export const LEDGER_CLASSES: Record<LedgerCategory, string> = {
  on_task: 'bg-ledger-task',
  screen: 'bg-ledger-screen',
  off_task: 'bg-ledger-off',
  break: 'bg-ledger-break',
  unverified: 'bg-ledger-unverified',
  paused: 'bg-ledger-paused',
  offline: 'bg-ledger-offline',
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

export function reasonText(reason: UnverifiedReason | null | undefined): string {
  return reason ? REASON_TEXT[reason] : '';
}

function compareIsoTime(a: string, b: string): number {
  const ta = Date.parse(a);
  const tb = Date.parse(b);
  if (Number.isFinite(ta) && Number.isFinite(tb) && ta !== tb) return ta - tb;
  return a.localeCompare(b);
}

export function upcomingSorted(items: readonly AssignmentView[], now?: Date | number): AssignmentView[] {
  void now;
  return items
    .filter(item => !isTerminalState(item.state))
    .sort((a, b) => {
      const dueDiff = compareIsoTime(a.due_by, b.due_by);
      if (dueDiff !== 0) return dueDiff;
      const startDiff = compareIsoTime(a.start_after, b.start_after);
      if (startDiff !== 0) return startDiff;
      return a.assignment_id.localeCompare(b.assignment_id);
    });
}

export function formatTimer(seconds: number | null | undefined): string {
  const safe = seconds != null && Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  const sec = safe % 60;
  const totalMinutes = Math.floor(safe / 60);
  if (safe < 3600) {
    return `${String(totalMinutes).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
  }
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  return `${hours}:${String(minutes).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

export function remainingText(live: LiveStatus | null | undefined): string {
  const rem = live?.remaining_seconds;
  if (rem == null || !Number.isFinite(rem)) return '';
  if (rem <= 0) return 'Goal reached';
  if (rem < 60) return '< 1 min left';
  if (rem < 3600) return `${Math.ceil(rem / 60)} min left`;
  const totalMinutes = Math.ceil(rem / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return minutes === 0 ? `${hours} h left` : `${hours} h ${minutes} min left`;
}

export type LedgerTotalsInput = LedgerTotals | Partial<Record<LedgerCategory, number>> | null | undefined;

function isLedgerTotals(value: LedgerTotals | Partial<Record<LedgerCategory, number>>): value is LedgerTotals {
  return 'seconds' in value && typeof value.seconds === 'object' && value.seconds !== null;
}

export function normalizeLedgerSeconds(totals: LedgerTotalsInput): Record<LedgerCategory, number> {
  const source: Partial<Record<LedgerCategory, number>> = totals
    ? (isLedgerTotals(totals) ? totals.seconds : totals)
    : {};
  const result = {} as Record<LedgerCategory, number>;
  for (const cat of LEDGER_ORDER) {
    const raw = source[cat];
    result[cat] = typeof raw === 'number' && Number.isFinite(raw) && raw > 0 ? raw : 0;
  }
  return result;
}

const ELAPSED_CATEGORIES: readonly LedgerCategory[] = [
  'on_task',
  'screen',
  'off_task',
  'break',
  'unverified',
];

export function elapsedSecondsFromTotals(totals: LedgerTotals | null | undefined): number {
  const seconds = normalizeLedgerSeconds(totals);
  return ELAPSED_CATEGORIES.reduce((sum, cat) => sum + seconds[cat], 0);
}

export function formatLedgerMinutes(seconds: number): string {
  return seconds < 60 ? '< 1 min' : `${Math.round(seconds / 60)} min`;
}

export function ledgerAriaLabel(totals: LedgerTotalsInput): string {
  const seconds = normalizeLedgerSeconds(totals);
  const parts: string[] = [];
  for (const cat of LEDGER_ORDER) {
    const sec = seconds[cat];
    if (sec > 0) {
      parts.push(`${formatLedgerMinutes(sec)} ${LEDGER_LABELS[cat]}`);
    }
  }
  return parts.length > 0 ? parts.join(', ') : 'No time recorded yet';
}

export function kindLabel(kind: AssignmentKind): string {
  return kind === 'study_block' ? 'Study block' : 'Homework';
}

export function handinMethodLabel(method: HandinMethod): string {
  switch (method) {
    case 'photo': return 'photo';
    case 'file': return 'file';
    case 'mark_done': return 'mark as done';
  }
}

export function assignmentErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return 'Another assignment is already running.';
    if (error.status === 423) return 'Locked during an assignment.';
    if (error.status === 429) return 'Too many tries. Wait 10 minutes.';
  }
  return errorMessage(error);
}

export const ADMIN_SESSION_MS = 10 * 60 * 1000;

let adminUnlockedUntil: number | null = null;
let adminExpiryTimer: ReturnType<typeof setTimeout> | null = null;
const adminListeners = new Set<() => void>();

function emitAdminSession(): void {
  adminListeners.forEach(listener => listener());
}

export function clearAdminUnlocked(): void {
  if (adminExpiryTimer !== null) {
    clearTimeout(adminExpiryTimer);
    adminExpiryTimer = null;
  }
  if (adminUnlockedUntil !== null) {
    adminUnlockedUntil = null;
    emitAdminSession();
  }
}

export function markAdminUnlocked(durationMs = ADMIN_SESSION_MS): void {
  if (adminExpiryTimer !== null) {
    clearTimeout(adminExpiryTimer);
    adminExpiryTimer = null;
  }
  if (!Number.isFinite(durationMs) || durationMs <= 0) {
    if (adminUnlockedUntil !== null) {
      adminUnlockedUntil = null;
      emitAdminSession();
    }
    return;
  }
  adminUnlockedUntil = Date.now() + durationMs;
  adminExpiryTimer = setTimeout(() => {
    clearAdminUnlocked();
  }, durationMs);
  emitAdminSession();
}

export function isAdminUnlocked(): boolean {
  return adminUnlockedUntil !== null && Date.now() < adminUnlockedUntil;
}

function subscribeAdminSession(listener: () => void): () => void {
  adminListeners.add(listener);
  return () => {
    adminListeners.delete(listener);
  };
}

export function useAdminUnlocked(): boolean {
  return useSyncExternalStore(subscribeAdminSession, isAdminUnlocked, isAdminUnlocked);
}
