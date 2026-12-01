import { useEffect, useRef } from 'react';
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
 * is active.
 */
export function CheckToastHost({ enabled }: CheckToastHostProps) {
  const check = useCurrentCheck(enabled);
  const initializedRef = useRef(false);
  const announcedPeekRef = useRef<Set<string>>(new Set());
  const announcedCloudRef = useRef<Set<string>>(new Set());
  const announcedVerdictRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!enabled) {
      initializedRef.current = false;
      announcedPeekRef.current.clear();
      announcedCloudRef.current.clear();
      announcedVerdictRef.current.clear();
      return;
    }

    const status = check.data;
    if (!isCheckStatus(status)) return;

    if (!initializedRef.current) {
      initializedRef.current = true;
      if (status.last?.check_id) {
        announcedVerdictRef.current.add(status.last.check_id);
      }
    }

    if (status.check_id != null && status.state !== 'idle') {
      const id = status.check_id;
      const needPeek = status.by_guardian && !announcedPeekRef.current.has(id);
      const needCloud = status.state === 'sent_to_cloud' && !announcedCloudRef.current.has(id);

      if (needPeek && needCloud) {
        announcedPeekRef.current.add(id);
        announcedCloudRef.current.add(id);
        notify({ message: 'Your guardian asked for a check · Sent to cloud AI.', tone: 'info' });
      } else if (needPeek) {
        announcedPeekRef.current.add(id);
        notify({ message: 'Your guardian asked for a check.', tone: 'info' });
      } else if (needCloud) {
        announcedCloudRef.current.add(id);
        notify({ message: 'Sent to cloud AI.', tone: 'info' });
      }
    }

    if (status.last != null && !announcedVerdictRef.current.has(status.last.check_id)) {
      const verdict = status.last;
      announcedVerdictRef.current.add(verdict.check_id);

      // Privacy fallback: a sub-1s Peek or tier-3 cloud check can finish between polls,
      // so still tell the student in the verdict toast if we missed the in-flight state.
      const missedPeek = Boolean(verdict.cmd_id) && !announcedPeekRef.current.has(verdict.check_id);
      const missedCloud = verdict.tier === 3 && !announcedCloudRef.current.has(verdict.check_id);
      if (missedPeek) announcedPeekRef.current.add(verdict.check_id);
      if (missedCloud) announcedCloudRef.current.add(verdict.check_id);

      const outcome = verdict.label === 'UNCLEAR'
        ? { text: reasonText(verdict.reason) || "Couldn't tell", tone: 'info' as const }
        : ACTIVITY_TOAST[verdict.label];

      const prefix = missedPeek && missedCloud
        ? 'Guardian check (cloud AI): '
        : missedPeek
          ? 'Guardian check: '
          : missedCloud
            ? 'Cloud AI check: '
            : 'Check result: ';

      notify({ message: `${prefix}${outcome.text}.`, tone: outcome.tone });
    }
  }, [enabled, check.data]);

  return null;
}
