import { useEffect, useRef, useState } from 'react';
import type { ActivityLabel, CheckStatus } from '../../client';
import { reasonText } from '../../lib/assignments';
import { useCurrentCheck } from '../../lib/queries';
import { notify, type ToastTone } from '../../lib/toast';

export interface CheckToastHostProps {
  enabled: boolean;
}

function isCheckStatus(value: unknown): value is CheckStatus {
  return value !== null && typeof value === 'object' && !Array.isArray(value) && 'state' in value;
}

const ACTIVITY_TOAST: Record<Exclude<ActivityLabel, 'UNCLEAR'>, { text: string; tone: ToastTone }> = {
  WRITING: { text: 'Writing', tone: 'success' },
  READING: { text: 'Reading', tone: 'success' },
  SCREEN_WORK: { text: 'On a screen', tone: 'info' },
  PHONE_IN_USE: { text: 'Phone in use', tone: 'warning' },
  HEAD_DOWN: { text: 'Head down', tone: 'warning' },
  OTHER: { text: 'Off task', tone: 'warning' },
};

/**
 * Announces transient activity-check events (guardian Peek, cloud AI upload,
 * and check verdicts) as toasts across every Console screen while an assignment
 * is active (or while a check already in flight finishes).
 */
export function CheckToastHost({ enabled }: CheckToastHostProps) {
  const [openCheckId, setOpenCheckId] = useState<string | null>(null);
  const [prevPolling, setPrevPolling] = useState(false);
  const [staleUpdatedAt, setStaleUpdatedAt] = useState<number | null>(null);

  const polling = enabled || openCheckId !== null;
  const check = useCurrentCheck(polling);

  // When polling turns back on, ignore any previously cached snapshot until a fresh fetch arrives.
  if (polling !== prevPolling) {
    setPrevPolling(polling);
    if (polling && check.dataUpdatedAt > 0) {
      setStaleUpdatedAt(check.dataUpdatedAt);
    } else if (!polling && staleUpdatedAt !== null) {
      setStaleUpdatedAt(null);
    }
  }

  const isFresh = polling && (staleUpdatedAt === null || check.dataUpdatedAt !== staleUpdatedAt);
  if (isFresh && staleUpdatedAt !== null) {
    setStaleUpdatedAt(null);
  }

  const freshStatus = isFresh && isCheckStatus(check.data) ? check.data : null;
  if (freshStatus) {
    if (freshStatus.state !== 'idle' && freshStatus.check_id != null) {
      if (openCheckId !== freshStatus.check_id) setOpenCheckId(freshStatus.check_id);
    } else if (freshStatus.state === 'idle' && openCheckId !== null) {
      setOpenCheckId(null);
    }
  }

  const wasPollingRef = useRef(false);
  const initializedRef = useRef(false);
  const announcedPeekRef = useRef<Set<string>>(new Set());
  const announcedCloudRef = useRef<Set<string>>(new Set());
  const announcedVerdictRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const announceVerdict = (status: CheckStatus) => {
      if (status.last == null || announcedVerdictRef.current.has(status.last.check_id)) return;
      const verdict = status.last;
      announcedVerdictRef.current.add(verdict.check_id);

      const isGuardian = Boolean(verdict.cmd_id);
      const missedCloud = verdict.tier === 3 && !announcedCloudRef.current.has(verdict.check_id);
      if (isGuardian) announcedPeekRef.current.add(verdict.check_id);
      if (missedCloud) announcedCloudRef.current.add(verdict.check_id);

      const outcome = verdict.label === 'UNCLEAR'
        ? { text: reasonText(verdict.reason) || "Couldn't tell", tone: 'info' as const }
        : ACTIVITY_TOAST[verdict.label];

      const prefix = isGuardian && missedCloud
        ? 'Guardian check (cloud AI): '
        : isGuardian
          ? 'Guardian check: '
          : missedCloud
            ? 'Cloud AI check: '
            : 'Check result: ';

      notify({
        id: `check:${verdict.check_id}`,
        message: `${prefix}${outcome.text}.`,
        tone: outcome.tone,
      });
    };

    if (!polling) {
      // If an in-flight check just resolved to idle after enabled turned false, openCheckId cleared
      // during render before this effect ran; announce its closing verdict before resetting refs.
      if (wasPollingRef.current && initializedRef.current && staleUpdatedAt === null && isCheckStatus(check.data)) {
        announceVerdict(check.data);
      }
      wasPollingRef.current = false;
      initializedRef.current = false;
      announcedPeekRef.current.clear();
      announcedCloudRef.current.clear();
      announcedVerdictRef.current.clear();
      return;
    }

    wasPollingRef.current = true;
    if (!freshStatus) return;

    if (!initializedRef.current) {
      initializedRef.current = true;
      if (freshStatus.last?.check_id) {
        announcedVerdictRef.current.add(freshStatus.last.check_id);
      }
    }

    if (freshStatus.check_id != null && freshStatus.state !== 'idle') {
      const id = freshStatus.check_id;
      const toastId = `check:${id}`;
      const needCloud = freshStatus.state === 'sent_to_cloud' && !announcedCloudRef.current.has(id);

      if (needCloud) {
        announcedCloudRef.current.add(id);
        if (freshStatus.by_guardian) {
          announcedPeekRef.current.add(id);
          notify({ id: toastId, message: 'Your guardian asked for a check · Sent to cloud AI.', tone: 'info' });
        } else {
          notify({ id: toastId, message: 'Sent to cloud AI.', tone: 'info' });
        }
      } else if (freshStatus.by_guardian && !announcedPeekRef.current.has(id)) {
        announcedPeekRef.current.add(id);
        notify({ id: toastId, message: 'Your guardian asked for a check.', tone: 'info' });
      }
    }

    announceVerdict(freshStatus);
  }, [polling, freshStatus, staleUpdatedAt, check.data]);

  return null;
}
